# Reachy Mini camera with NVIDIA DeepStream

Plug the Reachy Mini into the Jetson over USB. This example opens its camera and
streams a live 640 × 360 MJPEG preview to your browser through Celeste. It uses
only the camera and leaves the motors and microphone alone.

## Run on Thor

Tested on Jetson AGX Thor running prefix-os with L4T R39.2.1 and CUDA 13.2.
The computer running Celeste needs read access to the private
[DeepStream packages](https://prefix.dev/channels/@prefix-dev/nvidia/packages/deepstream-core).
If needed, sign in with `pixi auth login prefix.dev --oauth --oauth-scope channel:read`.

From this directory, run the following command, replacing `thor` with your device name.

```sh
celeste run --device thor
```

Once the first frame arrives, open [the preview](http://127.0.0.1:8080/).
The server listens on the device's loopback interface. Press Ctrl-C in the
terminal to stop capture and release the camera. Closing the browser alone
leaves capture running.

To check the stream without a browser, run `python3 check_stream.py` from
this directory in another terminal. It checks 61 frames for JPEG boundaries
and changes, reports the received frame rate and saves nothing to disk.
Run `python3 -m unittest` for the camera selection tests without a device.

## Pipeline

1. The app looks for a Reachy Mini in Linux's video devices and picks index 0
   to skip the metadata node. If the camera is busy, stop any other app using it.
2. GStreamer's `v4l2src` captures 1920 × 1080 MJPEG at 60 fps on the tested
   camera. `jpegdec` decodes on the CPU because [Thor's V4L2 decoder lacks
   MJPEG support](https://docs.nvidia.com/metropolis/deepstream/9.1/text/DS_plugin_gst-nvvideo4linux2.html).
3. DeepStream 9.2's `nvvideoconvert` scales to 640 × 360 NV12 in NVIDIA memory
   (NVMM). A second conversion returns I420 in system memory for `jpegenc`.
4. The HTTP server keeps only the latest JPEG so slow viewers skip frames.
   This example demonstrates scaling and color conversion without a model.

The manifest pins the experimental DeepStream build. Its Jetson dependencies
target R39.2.1. Older Thor images may need a different package set.
