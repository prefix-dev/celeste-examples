"""Photos of pomegranate trees with their fruit outlined, read straight from their zip file.

Giménez-Gallego et al., https://doi.org/10.5281/zenodo.10715491, CC BY 4.0.
"""

import zipfile
from pathlib import Path, PurePosixPath

import torch
from PIL import Image
from torch.hub import download_url_to_file
from torchvision import tv_tensors
from torchvision.transforms.v2.functional import pil_to_tensor

URL = "https://zenodo.org/records/10715491/files/Dataset_pomegranate_400.zip"
SHA256 = "895747f15cd807920ac3cb21b12b51598fd7033e42def96543e7507dcec3d508"
CACHE = Path("data/pomegranates")

# A photo and a mask that is 1 on every fruit and 0 elsewhere, both 640x480.
Sample = tuple[tv_tensors.Image, tv_tensors.Mask]


def load(split: str, device: torch.device) -> list[Sample]:
    """Return the `train`, `val` or `test` photos of the dataset, in the memory of `device`."""
    archive = CACHE / "pomegranates.zip"
    if not archive.exists():
        print("Downloading the photos (40 MB)")
        CACHE.mkdir(parents=True, exist_ok=True)
        # Checks the hash and renames a finished download into place, so an interrupted run
        # leaves no broken file behind for the next one.
        download_url_to_file(URL, str(archive), hash_prefix=SHA256, progress=False)

    photos, masks = {}, {}
    with zipfile.ZipFile(archive) as files:
        for name in sorted(files.namelist()):
            path = PurePosixPath(name)
            if path.parent.parent.name != split or path.suffix not in (".jpg", ".png"):
                continue
            # Pillow, because AMD's torchvision for Windows cannot read image files.
            picture = Image.open(files.open(name))
            if path.parent.name == "images":
                photos[path.stem] = pil_to_tensor(picture.convert("RGB"))
            else:
                # One file per fruit, named after its photo and a number.
                photo = path.stem.rpartition("_")[0]
                fruit = pil_to_tensor(picture.convert("L"))[0] > 0
                masks[photo] = masks.get(photo, False) | fruit
    return [
        (tv_tensors.Image(photo.to(device)), tv_tensors.Mask(masks[name].long().to(device)))
        for name, photo in photos.items()
    ]
