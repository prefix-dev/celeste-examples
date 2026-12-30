# Celeste examples

Pixi projects to run on a device with the `celeste` CLI. Each directory is one example with its own README.

| Example | Shows | Runs on |
| --- | --- | --- |
| [python-colors](python-colors) | A colorful device report, the quickest first run | Any device |
| [port-forward](port-forward) | A web dashboard on the device, opened in your browser | Any device |
| [rerun](rerun) | A simulated rover, watched live in Rerun on your computer | Any device |
| [ros-robot](ros-robot) | A simulated ROS 2 TurtleBot3, shown in RViz2 and driven from your computer | Any device |
| [eink-chat](eink-chat) | Send a message to every device in a fleet, shown on a six-color e-ink display | Raspberry Pi Zero 2 W with a Pimoroni Inky Impression 4" |
| [star-tracker](star-tracker) | The stars, planets and space station above your location, on a web page and an e-ink display | Any device, optionally a Raspberry Pi Zero 2 W with a Pimoroni Inky Impression 4" |
| [isaac-apriltag](isaac-apriltag) | Isaac ROS AprilTag on the GPU locating a camera, watched in Rerun | NVIDIA Jetson AGX Thor |
| [pytorch-cuda](pytorch-cuda) | The CPU against an NVIDIA GPU, rendering the same Mandelbrot zoom | Linux or Windows with an NVIDIA GPU |
| [segmentation-finetune](segmentation-finetune) | Fine-tuning a segmentation model on the GPU, with the results sent back to your computer | NVIDIA Jetson with CUDA 13, or Linux or Windows with an AMD Ryzen AI Max |
| [mojo-mandelbrot](mojo-mandelbrot) | Python against Mojo on the CPU and the GPU | Linux or macOS |

## Run one

Install the `celeste` CLI:

```sh
pixi auth login prefix.dev --oauth --oauth-scope channel:read
pixi global install -c https://prefix.dev/prefix-os/experimental celeste
```

Then run an example:

```sh
git clone https://github.com/prefix-dev/celeste-examples
cd celeste-examples/python-colors
celeste run --device <device>
```

On a macOS or Windows device, add `--isolation best-effort`.

## License

[BSD 3-Clause](LICENSE).
