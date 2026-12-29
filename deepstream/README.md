# USB camera with NVIDIA DeepStream

Plug a USB camera into the Jetson. The example opens the first camera in
numeric device order and streams a 640 × 360 MJPEG preview through Celeste.

## Run on Jetson

Use a Jetson AGX Thor running prefix-os with L4T R39.2.1 and CUDA 13.2.
The computer running Celeste needs read access to the private
[DeepStream packages](https://prefix.dev/channels/@prefix-dev/nvidia/packages/deepstream-core).
If needed, sign in with `pixi auth login prefix.dev --oauth --oauth-scope channel:read`.

TensorRT ships separate kernels for each GPU architecture, so the manifest
declares two platforms: `thor` (CUDA arch 11.0) and `nano` (Orin Nano, CUDA
arch 8.7). Each one locks the TensorRT resources built for its GPU.

From this directory, run the following command, replacing `thor` with your device name.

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

With **Original** selected, run `python3 check_stream.py` from
this directory in another terminal. It checks 61 frames for JPEG boundaries
and changes, reports the received frame rate and saves nothing to disk.
Run `python3 -m unittest` for the local tests without a device.

## Play a video instead of the camera

The app plays `video.mp4` from this directory in a loop when that file exists,
so you can try it without a camera. This command downloads a one-minute clip of
people walking (6 MB) and verifies its SHA-256.

```sh
python3 fetch_video.py
celeste run --device thor
```

To use your own clip, save it as `video.mp4`. It must be an MP4 with H.264 video.
Move the file out of this directory to go back to the camera.

The clip is `face-demographics-walking.mp4` from
[Intel's sample videos](https://github.com/intel-iot-devkit/sample-videos),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Segment people on Thor

Stop any running preview, then run these commands from this directory on
your computer. The first command downloads the 6 MB
[PP-HumanSeg model from OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/human_segmentation_pphumanseg)
and verifies its SHA-256. Celeste sends the model to the Jetson with the app.

```sh
python3 fetch_model.py
celeste run --device thor
```

You can open [the preview](http://127.0.0.1:8080/) right away. It shows a timer
while the engine builds and starts playing by itself.
TensorRT builds an FP16 engine on the device at startup, which takes about
80 seconds on Thor and 10 minutes on an Orin Nano. Celeste discards the working
directory on exit, so save the engine on your computer while the preview is
playing:

```sh
python3 save_engine.py
```

An engine only runs on the GPU it was built on, so build it on each kind of
device rather than on your computer. `save_engine.py` names the file after the
device's CUDA arch: `models/people.sm110.engine` for Thor and
`models/people.sm87.engine` for Orin. The next `celeste run` sends the saved
engines with the app, and the device loads the one for its GPU or builds its
own. Delete a file after changing the model or TensorRT.

- **People** starts with a 65% overlay. Step into view and adjust **Overlay
  opacity** to compare the highlighted area with the camera image.
- **Mask** shows people in dark red against a teal background.
  Multiple people share one class. An empty scene can give a solid color.
- **Original** shows the full-resolution preview without the overlay.
  Inference keeps running so you can switch back immediately.

To skip model loading and inference on the next run, move `models/people.onnx`
out of this directory. The regular effects work without it.

The segmentation branch batches one frame at a time with `nvstreammux`.
[`nvinfer`](models/people.txt) normalizes RGB values to [−1, 1] and classifies
each pixel in a 192 × 192 image. [`nvsegvisual`](https://docs.nvidia.com/deepstream/text/DS_plugin_gst-nvsegvisual)
renders the overlay or mask at that resolution before scaling back to 640 × 360.
Fine edges may look soft. The original preview bypasses this branch.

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

The manifest pins the experimental DeepStream build. Its Jetson dependencies
target R39.2.1. Older Thor images may need a different package set.
