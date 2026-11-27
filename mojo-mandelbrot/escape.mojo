# The escape-time loop and the frame protocol that cpu.mojo and gpu.mojo share.
#
# race.py starts each lane with `mojo run`, which compiles in memory and needs
# no C compiler or linker on the device. A lane renders a frame's escape times
# at `supersample` x `supersample` points per pixel, then colors and averages
# them down to RGB pixels, as `to_pixels` in race.py does. It first writes one
# text line:
#
#   ready <name>          it renders frames from now on
#   unavailable <reason>  it can't, and exits
#
# and then serves frames until standard input closes:
#
#   request  8 float64: width, height (in points), center x, center y, step,
#            iterations, CPU worker threads, supersample
#   reply    1 float64: seconds spent rendering and coloring
#            (width / supersample) * (height / supersample) RGB pixels,
#            3 bytes each, row by row
#
# Frames travel as raw native-endian bytes, so their parameters reach Mojo
# exactly as Python computed them.

from std.ffi import external_call
from std.math import cos, log2

comptime ESCAPE_RADIUS_SQUARED = 65536.0
comptime REQUEST_VALUES = 8
comptime TAU = 6.283185307179586


@always_inline
def escape_times[
    width: Int
](x: SIMD[DType.float64, width], y: Float64, iterations: Int) -> SIMD[
    DType.float64, width
]:
    """Smooth escape times of `x + iy`, or -1 for points that never escape.

    Every lane runs the scalar loop in race.py; lanes that have escaped keep
    iterating, masked out, until all are done. The CPU runs eight lanes per
    call, a GPU thread one. Results match Python's except where rounding
    differences grow at the chaotic edge of the set.
    """
    comptime Vec = SIMD[DType.float64, width]
    var zr = Vec(0)
    var zi = Vec(0)
    var result = Vec(-1)
    var done = SIMD[DType.bool, width](fill=False)
    for n in range(iterations):
        var zr2 = zr * zr
        var zi2 = zi * zi
        var magnitude = zr2 + zi2
        var escaping = magnitude.gt(ESCAPE_RADIUS_SQUARED) & ~done
        if escaping.reduce_or():
            var smooth = Float64(n + 1) - log2(log2(magnitude) * 0.5)
            result = escaping.select(smooth, result)
            done |= escaping
            if done.reduce_and():
                break
        zi = 2.0 * zr * zi + y
        zr = zr2 - zi2 + x
    return result


@always_inline
def channel(shade: Float64, phase: Float64) -> Float64:
    # Mojo has no float64 cosine on NVIDIA GPUs. A float32 one is still far
    # finer than the 256 levels a color channel ends up with.
    return 0.5 + 0.5 * Float64(cos(Float32(TAU * (shade + phase))))


@always_inline
def color_pixel(
    times: Pointer[Float64, _],
    w: Int,
    supersample: Int,
    row: Int,
    column: Int,
    rgb: Pointer[mut=True, UInt8, _],
    pixel: Int,
):
    """Color the points of pixel (`row`, `column`) and store their average as pixel number `pixel`."""
    var r: Float64 = 0.0
    var g: Float64 = 0.0
    var b: Float64 = 0.0
    for dy in range(supersample):
        var base = (row * supersample + dy) * w + column * supersample
        for dx in range(supersample):
            var t = times[unsafe_offset=base + dx]
            if t >= 0.0:
                var shade = log2(t + 8.0) * 0.5
                r += channel(shade, 0.5)
                g += channel(shade, 0.6)
                b += channel(shade, 0.7)
    var scale = 255.0 / Float64(supersample * supersample)
    rgb[unsafe_offset=3 * pixel] = UInt8(Int(r * scale + 0.5))
    rgb[unsafe_offset=3 * pixel + 1] = UInt8(Int(g * scale + 0.5))
    rgb[unsafe_offset=3 * pixel + 2] = UInt8(Int(b * scale + 0.5))


def read_request(mut request: List[Float64]) -> Bool:
    """Read the next request into `request`; False once standard input has closed."""
    var bytes = request.unsafe_ptr().unsafe_bitcast[UInt8]()
    var size = REQUEST_VALUES * 8
    var done = 0
    while done < size:
        var got = external_call["read", Int](
            Int32(0), bytes.unsafe_offset(done).unsafe_bitcast[NoneType](), size - done
        )
        if got <= 0:
            return False
        done += got
    return True


def write_bytes(bytes: Pointer[UInt8, _], size: Int):
    """Write `size` bytes to standard output."""
    var done = 0
    while done < size:
        var wrote = external_call["write", Int](
            Int32(1), bytes.unsafe_offset(done).unsafe_bitcast[NoneType](), size - done
        )
        if wrote <= 0:
            return
        done += wrote


def write_reply(seconds: Float64, rgb: Pointer[UInt8, _], pixels: Int):
    """Write a reply: the render time, then `pixels` RGB pixels."""
    var header = List[Float64](length=1, fill=seconds)
    write_bytes(header.unsafe_ptr().unsafe_bitcast[UInt8](), 8)
    write_bytes(rgb, 3 * pixels)
