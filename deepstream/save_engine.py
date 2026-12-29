"""Save the TensorRT engine the device built, so its next run can skip the build.

An engine only runs on the GPU it was built on, so it is saved per CUDA arch:
models/people.sm110.engine for Thor and models/people.sm87.engine for Orin.
"""

from pathlib import Path
from urllib.request import urlopen

MODELS = Path(__file__).parent / "models"

if __name__ == "__main__":
    with urlopen("http://127.0.0.1:8080/engine", timeout=60) as response:
        arch = response.headers["X-Engine-Arch"]
        engine = MODELS / f"people.sm{arch}.engine"
        engine.write_bytes(response.read())
    print(f"Saved {engine}. Delete it after changing the model or TensorRT.")
