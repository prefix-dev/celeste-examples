# Reachy Mini

Talk to a [Reachy Mini Lite](https://huggingface.co/docs/reachy_mini) plugged into a device over
USB. Reachy listens all the time through its own microphone, answers out loud through its own
speaker, and nods, shakes its head, wiggles its antennas or dances while it talks. While it waits,
it slowly looks around a little. With the camera on, it looks through the camera in its head before
it answers, so you can ask it what it sees.
Everything runs on the device: three small models on its GPU, no cloud.

| Part | What runs it |
| --- | --- |
| Ears | [Voxtral Mini 3B](https://huggingface.co/mistralai/Voxtral-Mini-3B-2507) turns what you say into text |
| Brain | [Qwen3-VL 4B Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) answers, looking at a camera frame when the camera is on, and picks moves |
| Mouth | [Soprano 1.1 80M](https://huggingface.co/ekwek/Soprano-1.1-80M) speaks the answer |
| Body | Pollen Robotics' `reachy-mini-daemon` drives the motors over the robot's USB serial port |

All three models run in conda-forge's [llama.cpp](https://github.com/ggml-org/llama.cpp), built for
CUDA 13, which includes Jetson Thor's GPU. A page on port 8080 shows the conversation, switches the
camera and the microphone on and off, sets how loud Reachy talks, and takes typed messages too.

## Run it

It runs on an NVIDIA Jetson AGX Thor. Plug the Reachy Mini Lite's USB cable into the Thor and power
the robot on. From this directory:

```sh
celeste run --node <device>
```

The app reaches the robot's motor port, microphone, speaker and camera without a grant, like every
app on a prefix-os image, and the daemon finds the motor port by itself. On an image from before
December 2026, which gives apps neither the serial ports nor the sound card, add
`--usb-serial /dev/ttyACM0` (`ls /dev/ttyACM*` in `celeste shell --node <device>` shows the
number), and Reachy can only be typed to.

The first run sends the device llama.cpp and the three models, about 6 GB; later runs send only
what changed. `run` forwards the page and says where:

```text
celeste: chat (8080) at http://127.0.0.1:8080
```

The page is up right away and says what Reachy is doing while it starts: loading the models takes a
minute, more on the first run. Once it says Reachy is waiting for you, say hello. The two switches at the top turn the camera and the microphone on and off,
and say plainly which is on. With the microphone off, the app closes it and records nothing; you can
still type to Reachy. With the camera off, Reachy answers without looking. The volume slider next
to them sets how loud Reachy talks, from its next answer on. Ctrl-C stops the app, and Reachy goes
to sleep.

No robot at hand? `pixi run sim` runs the app on a linux-64 computer with a simulated robot. There
you type to Reachy on the page, and it answers in text.

## The models are conda packages

Each model ships as a conda package, so a device gets it like any other dependency: pinned in
`pixi.lock`, cached on the device, and fetched again only when it changes. The packages come from
one recipe, [`models/recipe.yaml`](models/recipe.yaml), which repackages a GGUF model and its
multimodal projector from Hugging Face. [`models/variants.yaml`](models/variants.yaml) lists the
models, each pinned to a Hugging Face revision and checksums, and versioned by that revision's date.
A package puts its files in `share/llama.cpp/models` in the environment, where `llm.py` finds them.

To add or update a model, edit `variants.yaml`, then build the packages, upload them to the
[proto-model-forge](https://prefix.dev/channels/proto-model-forge) channel, and lock the new
versions:

```sh
pixi run build-models
pixi auth login prefix.dev
pixi run upload-models
pixi update
```

The next `celeste run` sends the device only the model that changed.

## What it shows

- One `pixi.toml` holds the robot SDK, a GPU LLM runtime and the models; the device needs nothing
  installed but the GPU driver.
- Models are versioned, locked and updated like code, through a conda channel.
- On Linux the app runs with strict isolation, as an account of its own, and still reaches the GPU,
  the robot's sound card and camera, and the one serial port `--usb-serial` grants.
