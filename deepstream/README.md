# USB camera with NVIDIA DeepStream

Plug a USB camera into the Jetson. The example opens the first camera in
numeric device order and streams a 640 × 360 MJPEG preview through Celeste.

## Run on Jetson

Use a Jetson AGX Thor or Orin Nano running prefix-os with L4T R39.2.1 and CUDA 13.2.
The computer running Celeste needs read access to the private
[DeepStream packages](https://prefix.dev/channels/@prefix-dev/nvidia/packages/deepstream-core).
If needed, sign in with `pixi auth login prefix.dev --oauth --oauth-scope channel:read`.

From this directory, run the following command, replacing `thor` with your device name (for example, `jetson-orin-nano`).

```sh
celeste run --device thor
```

Once the first frame arrives, open [the preview](http://127.0.0.1:8080/).
The server listens on the device's loopback interface. Press Ctrl-C in the
terminal to stop capture and release the camera. Closing the browser alone
leaves capture running.

A headless Orin Nano can print `No EGL Display` and
`nvbufsurftransform: Could not get EGL display connection` at startup.
This pipeline uses CUDA for frame copies. If you see `Streaming at` and
the preview updates, no display is needed. Repeated `Failed in mem copy`
messages or a frozen preview indicate a separate problem.

To check the stream without a browser, run `python3 check_stream.py` from
this directory in another terminal. It checks 61 frames for JPEG boundaries
and changes, reports the received frame rate and saves nothing to disk.
Run `python3 -m unittest` for the camera selection tests without a device.

## Try the effects

Choose **Neon** for cyan and magenta edges, **Thermal** for a false-color
brightness map, **Kaleidoscope** for twelve mirrored wedges, or **Pixelate**
for chunky blocks. Thermal uses a regular RGB camera and cannot measure
temperature. Adjust the strength, zoom up to 3×, or mirror the image.
**Reset** returns to the original view. All viewers share the same settings
until the app stops. Reload the page to pick up changes from another viewer.

The raw MJPEG stream is at [`/stream`](http://127.0.0.1:8080/stream).
Read the current controls with `GET /settings` or change them from a terminal.

```sh
curl -H 'Content-Type: application/json' \
  -d '{"effect":"Neon","strength":85,"zoom":1.5,"mirror":true}' \
  http://127.0.0.1:8080/settings
```

## Pipeline

1. The app selects the lowest numbered `/dev/videoN` with index 0 to skip
   metadata nodes. If the camera is busy, stop any other app using it.
2. GStreamer's `v4l2src` negotiates MJPEG or raw video, preferring 30–60 fps
   up to 1080p. The app center-crops to 16:9 before scaling. For MJPEG,
   `jpegdec` decodes on the CPU because [Thor's V4L2 decoder lacks
   MJPEG support](https://docs.nvidia.com/metropolis/deepstream/9.1/text/DS_plugin_gst-nvvideo4linux2.html).
3. DeepStream 9.2's `nvvideoconvert` scales to 640 × 360 NV12 in NVIDIA memory
   (NVMM). A second conversion returns RGBA in system memory.
4. CuPy uploads the frame and runs [the CUDA kernel](effects.cu) on the Jetson.
   It compiles on first use with NVRTC. The result comes back to the CPU for
   JPEG encoding with Pillow. This keeps the example simple at the cost of
   extra copies.
5. The HTTP server keeps only the latest JPEG so slow viewers skip frames.

## Segmentation

The effects above use pixel values and geometry. To separate a person from
the background, add a trained segmentation model and its preprocessing and
output configuration. DeepStream's `nvstreammux` and `nvinfer` can run this
stage before the RGBA conversion. On the tested Thor, both plugins loaded,
but GStreamer could not find [`nvsegvisual`](https://docs.nvidia.com/deepstream/text/DS_plugin_gst-nvsegvisual).
A custom compositor could use the model's mask to blur or replace the background.
This example does not include a model or mask compositor.


The manifest pins the experimental DeepStream build. Its Jetson dependencies
target R39.2.1. Older Thor images may need a different package set.
