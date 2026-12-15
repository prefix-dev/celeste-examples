"""Download the pinned OpenCV Zoo PP-HumanSeg model before running Celeste."""

import hashlib
from pathlib import Path
from urllib.request import urlopen

MODEL = Path(__file__).parent / "models/people.onnx"
URL = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/"
    "48b10fa505aeb51fbd127fc60a5c660040e823b7/models/human_segmentation_pphumanseg/"
    "human_segmentation_pphumanseg_2023mar.onnx"
)
SHA256 = "552d8a984054e59b5d773d24b9b12022b22046ceb2bbc4c9aaeaceb36a9ddf24"


def verify(data):
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("PP-HumanSeg SHA-256 mismatch. Refusing to install the model.")


if __name__ == "__main__":
    with urlopen(URL, timeout=60) as response:
        data = response.read()
    verify(data)
    MODEL.write_bytes(data)
    print(f"Verified and installed {MODEL}")
