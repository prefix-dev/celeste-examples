# The Mojo GPU lane: one GPU thread per point, then one per pixel to color
# them, in float64 like the other lanes. See escape.mojo for the protocol.

from std.sys import has_accelerator
from std.time import perf_counter_ns
from max.gpu import global_idx
from max.gpu.host import DeviceContext

from escape import REQUEST_VALUES, color_pixel, escape_times, read_request, write_reply

comptime BLOCK = 128


def frame_kernel(
    times: Pointer[Float64, MutAnyOrigin],
    w: Int32,
    h: Int32,
    cx: Float64,
    cy: Float64,
    s: Float64,
    n: Int32,
):
    var index = Int(global_idx.x)
    var width = Int(w)
    var height = Int(h)
    if index >= width * height:
        return
    var i = index % width
    var j = index // width
    var x = cx + (Float64(i) + 0.5 - Float64(width) / 2.0) * s
    var y = cy - (Float64(j) + 0.5 - Float64(height) / 2.0) * s
    times[unsafe_offset=index] = escape_times[1](x, y, Int(n))[0]


def color_kernel(
    times: Pointer[Float64, MutAnyOrigin],
    w: Int32,
    ss: Int32,
    pw: Int32,
    ph: Int32,
    rgb: Pointer[UInt8, MutAnyOrigin],
):
    var pixel = Int(global_idx.x)
    var columns = Int(pw)
    if pixel >= columns * Int(ph):
        return
    color_pixel(times, Int(w), Int(ss), pixel // columns, pixel % columns, rgb, pixel)


def blocks(items: Int) -> Int:
    return (items + BLOCK - 1) // BLOCK


def serve() raises:
    var ctx = DeviceContext()
    print("ready", ctx.name(), flush=True)
    var request = List[Float64](length=REQUEST_VALUES, fill=0.0)
    var points = 0
    var times = ctx.enqueue_create_buffer[DType.float64](1)
    var rgb = ctx.enqueue_create_buffer[DType.uint8](1)
    var host = ctx.enqueue_create_host_buffer[DType.uint8](1)
    while read_request(request):
        var w = Int(request[0])
        var h = Int(request[1])
        var ss = Int(request[7])
        var pw = w // ss
        var ph = h // ss
        if w * h != points:
            points = w * h
            times = ctx.enqueue_create_buffer[DType.float64](points)
            rgb = ctx.enqueue_create_buffer[DType.uint8](3 * pw * ph)
            host = ctx.enqueue_create_host_buffer[DType.uint8](3 * pw * ph)
            ctx.synchronize()
        var start = perf_counter_ns()
        ctx.enqueue_function[frame_kernel](
            times,
            Int32(w),
            Int32(h),
            request[2],
            request[3],
            request[4],
            Int32(Int(request[5])),
            grid_dim=blocks(points),
            block_dim=BLOCK,
        )
        ctx.enqueue_function[color_kernel](
            times,
            Int32(w),
            Int32(ss),
            Int32(pw),
            Int32(ph),
            rgb,
            grid_dim=blocks(pw * ph),
            block_dim=BLOCK,
        )
        ctx.enqueue_copy(host, rgb)
        ctx.synchronize()
        var seconds = Float64(perf_counter_ns() - start) / 1e9
        write_reply(seconds, host.unsafe_ptr(), pw * ph)


def main():
    comptime if has_accelerator():
        try:
            serve()
        except e:
            print("unavailable", e, flush=True)
    else:
        print("unavailable no GPU that Mojo supports", flush=True)
