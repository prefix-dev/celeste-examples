# Fine-tune a segmentation model

Teaches a small pretrained model to find the fruit on pomegranate trees, as a picking robot would
need to, on the GPU of a Jetson or an AMD Ryzen AI Max. It scores the model on test photos before
and after training, and sends the fine-tuned model and a few predictions back to your computer.

## Run it

Use Celeste 0.21.0 or newer on both your computer and the device. From this directory, on a Jetson:

```sh
celeste run --device <device> start
```

On a Linux computer with an AMD Ryzen AI Max (Strix Halo), such as a GMKtec EVO-X2, choose the
`rocm` environment:

```sh
celeste run --device <device> -e rocm start
```

The first run sends the device PyTorch and its GPU libraries (3.2 GB for CUDA, 1.4 GB for ROCm),
and the device downloads the photos and the pretrained weights (53 MB). Later runs reuse all of it.
On a Jetson Thor, training takes about 35 seconds and the whole task about a minute.

Anything after `start` goes to the script, such as fewer or more passes over the photos than the
default 10:

```sh
celeste run --device <device> start --epochs 5
```

`pixi run start` trains on this computer instead, on the CPU. That took 17 minutes on two cores.

## What you get

The `start` task declares `outputs = ["results/**"]`, so these files appear in `results/` on your
computer when the run ends:

| File | Holds |
| --- | --- |
| `metrics.json` | The scores before and after, the training time and the device |
| `model.pt` | The fine-tuned weights, for torchvision's `lraspp_mobilenet_v3_large(num_classes=2)` |
| `predictions/*.png` | Six test photos: the labels in green, the model before in red and after in blue |

The score is the fruit IoU: the pixels that both the model and the labels call fruit, divided by
the pixels that either does. With the defaults it rose from 10.8% to 75.7% on a
Jetson Thor. The exact score can differ between runs.

For a run started with `--detach`, fetch the files when it is done:

```sh
celeste task outputs start --device <device>
```

## Model and photos

- **LR-ASPP with a MobileNetV3-Large backbone**, from torchvision, has 3.2 million parameters and
  a 13 MB weights file. Its pretrained weights know 20 kinds of objects, such as people and cars,
  but no fruit. The example gives it new last layers for background and fruit, so the score before
  training is that of a model that has not learned the task.
- **[Pomegranate tree photos](https://doi.org/10.5281/zenodo.10715491)** by Giménez-Gallego et al.
  (CC BY 4.0) are 400 photos from an orchard in Spain with every fruit outlined, in one 40 MB
  download. The authors split them into 280 to train on, 60 to validate and 60 to test. The example
  scores only the test photos. Use the validation photos, `dataset.load("val", device)`, to compare
  settings.

## Kept between runs

A fresh run starts from the project's files, so the downloads would be gone. This keeps them on the
device:

```toml
[tool.celeste.storage]
device = ["data/pomegranates", "data/torchvision-weights"]
```

`celeste storage list --device <device>` shows them, and `celeste storage delete data/pomegranates
--device <device>` deletes one.

## The AMD environment

conda-forge has no ROCm build of PyTorch, so the `rocm` environment takes it from
[rock-the-conda-strix](https://prefix.dev/channels/rock-the-conda-strix), an experimental channel
built for the Radeon GPUs of Strix Point (`gfx1150`) and Strix Halo (`gfx1151`). It has packages for
Linux only. The device needs the `amdgpu` kernel driver, and its applications need access to
`/dev/kfd` and `/dev/dri`.

## Use your own photos

Replace `load` in `dataset.py`. It returns a list of photos, each with a mask that is 1 on what you
want to find and 0 elsewhere. Give photos sides that are a multiple of 16, or the predictions shift
by a few pixels.
