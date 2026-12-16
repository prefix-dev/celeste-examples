"""Download a pinned sample clip of people walking to use instead of the camera."""

from pathlib import Path

from fetch_model import install

VIDEO = Path(__file__).parent / "video.mp4"
# Intel IoT DevKit sample videos, CC BY 4.0.
URL = (
    "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/"
    "57978890822836f2b4743852f04f62fc511757e4/face-demographics-walking.mp4"
)
SHA256 = "91af68da819a9c0caab06c6c21414e6ebdb378ff28fee90e1f937165bc1007c6"

if __name__ == "__main__":
    install(URL, SHA256, VIDEO)
