"""Teach a small pretrained segmentation model to find the fruit on pomegranate trees."""

import argparse
import json
import random
import time
from pathlib import Path

import torch
from torch import nn
from torchvision.models.segmentation import (
    LRASPP_MobileNet_V3_Large_Weights,
    lraspp_mobilenet_v3_large,
)
from torchvision.transforms import v2
from torchvision.utils import draw_segmentation_masks, save_image

import dataset

WEIGHTS = LRASPP_MobileNet_V3_Large_Weights.DEFAULT
WEIGHTS_CACHE = "data/torchvision-weights"
NORMALIZE = v2.Compose(
    [
        v2.ToDtype(torch.float32, scale=True),
        v2.Normalize(WEIGHTS.transforms().mean, WEIGHTS.transforms().std),
    ]
)
RESULTS = Path("results")
BATCH_SIZE = 8
CROP = 480
PREVIEWS = 6


def pretrained_model() -> nn.Module:
    """Return the pretrained model with new, untrained last layers for background and fruit."""
    model = lraspp_mobilenet_v3_large(weights=None, weights_backbone=None)
    model.load_state_dict(
        WEIGHTS.get_state_dict(model_dir=WEIGHTS_CACHE, progress=False, check_hash=True)
    )
    head = model.classifier
    head.low_classifier = nn.Conv2d(head.low_classifier.in_channels, 2, 1)
    head.high_classifier = nn.Conv2d(head.high_classifier.in_channels, 2, 1)
    return model


def train(model: nn.Module, samples: list[dataset.Sample], epochs: int) -> None:
    """Fine-tune every layer of `model` in place."""
    augment = v2.Compose(
        [
            v2.RandomResizedCrop(CROP, scale=(0.3, 1.0), antialias=True),
            v2.RandomHorizontalFlip(),
            v2.ColorJitter(brightness=0.3, contrast=0.3, saturation=0.3),
            NORMALIZE,
        ]
    )
    # The pretrained backbone needs smaller steps than the head that turns its features into
    # classes.
    optimizer = torch.optim.AdamW(
        [
            {"params": model.backbone.parameters(), "lr": 1e-4},
            {"params": model.classifier.parameters(), "lr": 1e-3},
        ]
    )
    steps = epochs * (len(samples) // BATCH_SIZE)
    schedule = torch.optim.lr_scheduler.PolynomialLR(optimizer, steps, power=0.9)

    # Evaluation mode keeps the pretrained batch normalization statistics instead of estimating
    # them again from batches of 8 photos. Every weight still trains.
    model.eval()
    for epoch in range(1, epochs + 1):
        started = time.perf_counter()
        order = random.sample(samples, len(samples))
        losses = []
        # Leaves out the last incomplete batch, so that every step averages as many photos.
        for start in range(0, len(order) - BATCH_SIZE + 1, BATCH_SIZE):
            batch = [augment(*sample) for sample in order[start : start + BATCH_SIZE]]
            photos = torch.stack([photo for photo, _ in batch])
            fruit = torch.stack([mask for _, mask in batch])
            loss = nn.functional.cross_entropy(model(photos)["out"], fruit)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            schedule.step()
            losses.append(loss.detach())
        loss = torch.stack(losses).mean().item()
        print(f"epoch {epoch:>2}/{epochs}  loss {loss:.3f}  {time.perf_counter() - started:.1f}s")


@torch.inference_mode()
def predict(model: nn.Module, samples: list[dataset.Sample]) -> list[torch.Tensor]:
    """Return where `model` sees fruit in each photo."""
    model.eval()
    return [model(NORMALIZE(photo).unsqueeze(0))["out"][0].argmax(0) == 1 for photo, _ in samples]


def fruit_iou(predictions: list[torch.Tensor], samples: list[dataset.Sample]) -> float:
    """Return the pixels both call fruit, divided by the pixels either does."""
    both = either = 0
    for predicted, (_, fruit) in zip(predictions, samples, strict=True):
        both += (predicted & fruit.bool()).sum().item()
        either += (predicted | fruit.bool()).sum().item()
    return both / either


def save_previews(
    samples: list[dataset.Sample], before: list[torch.Tensor], after: list[torch.Tensor]
) -> None:
    """Save evenly spaced test photos: as labelled, as predicted before, and after."""
    folder = RESULTS / "predictions"
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(PREVIEWS):
        index = number * len(samples) // PREVIEWS
        photo, fruit = samples[index]
        panels = [
            draw_segmentation_masks(photo, mask, alpha=0.6, colors=color)
            for mask, color in (
                (fruit.bool(), "limegreen"),
                (before[index], "red"),
                (after[index], "dodgerblue"),
            )
        ]
        save_image(torch.cat(panels, dim=2) / 255, folder / f"{number + 1}.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=10)
    epochs = parser.parse_args().epochs

    random.seed(0)
    torch.manual_seed(0)
    # PyTorch calls an AMD GPU "cuda" too.
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    name = torch.cuda.get_device_name() if device.type == "cuda" else "the CPU, no usable GPU found"
    print(f"Running on {name}")

    train_photos = dataset.load("train", device)
    test_photos = dataset.load("test", device)
    print(f"{len(train_photos)} photos to train on, {len(test_photos)} to test on")
    model = pretrained_model().to(device)

    before = predict(model, test_photos)
    iou_before = fruit_iou(before, test_photos)
    print(f"Fruit IoU before: {iou_before:.1%}")

    started = time.perf_counter()
    train(model, train_photos, epochs)
    seconds = time.perf_counter() - started

    after = predict(model, test_photos)
    iou_after = fruit_iou(after, test_photos)
    print(f"Fruit IoU after:  {iou_after:.1%}, trained in {seconds:.0f}s")

    save_previews(test_photos, before, after)
    # From the CPU, so that the file also loads on a computer without a GPU.
    torch.save(model.cpu().state_dict(), RESULTS / "model.pt")
    metrics = {
        "device": name,
        "epochs": epochs,
        "training_seconds": round(seconds, 1),
        "fruit_iou_before": round(iou_before, 4),
        "fruit_iou_after": round(iou_after, 4),
    }
    (RESULTS / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"Saved the model, metrics and {PREVIEWS} predictions in {RESULTS}/")


if __name__ == "__main__":
    main()
