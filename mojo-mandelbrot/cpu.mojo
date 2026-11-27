# The Mojo CPU lane: eight points per SIMD instruction, one row per task,
# spread over as many worker threads as race.py asks for. See escape.mojo for
# the protocol.

from std.time import perf_counter_ns
from max.algorithm import parallelize

from escape import REQUEST_VALUES, color_pixel, escape_times, read_request, write_reply

comptime LANES = 8
comptime Vec = SIMD[DType.float64, LANES]


def main():
    print("ready CPU", flush=True)
    var request = List[Float64](length=REQUEST_VALUES, fill=0.0)
    var points = List[Float64]()
    var pixels = List[UInt8]()
    while read_request(request):
        var w = Int(request[0])
        var h = Int(request[1])
        var cx = request[2]
        var cy = request[3]
        var s = request[4]
        var n = Int(request[5])
        var workers = Int(request[6])
        var ss = Int(request[7])
        var pw = w // ss
        var ph = h // ss
        if len(points) != w * h:
            points = List[Float64](length=w * h, fill=0.0)
            pixels = List[UInt8](length=3 * pw * ph, fill=0)
        var times = points.unsafe_ptr()
        var rgb = pixels.unsafe_ptr()

        def row(j: Int) {var w, var h, var cx, var cy, var s, var n, var times}:
            var y = cy - (Float64(j) + 0.5 - Float64(h) / 2.0) * s
            for i in range(0, w, LANES):
                var x = Vec(0)
                for k in range(LANES):
                    x[k] = cx + (Float64(i + k) + 0.5 - Float64(w) / 2.0) * s
                var escaped = escape_times[LANES](x, y, n)
                for k in range(min(LANES, w - i)):
                    times[unsafe_offset=j * w + i + k] = escaped[k]

        def color_row(r: Int) {var w, var ss, var pw, var times, var rgb}:
            for c in range(pw):
                color_pixel(times, w, ss, r, c, rgb, r * pw + c)

        var start = perf_counter_ns()
        parallelize(row, h, workers)
        parallelize(color_row, ph, workers)
        var seconds = Float64(perf_counter_ns() - start) / 1e9
        write_reply(seconds, rgb, pw * ph)
