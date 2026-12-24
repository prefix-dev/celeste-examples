"""Draws a message on a Pimoroni Inky Impression 4" (Spectra 6, 600x400).

Behind the text is the sender's fingerprint, drawn from their name: the same name always gives the
same print.
"""

import argparse
import base64
import io
import math
import os
import random
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

# The slowest has the best colors; faster ones are paler, most of all in blue and green.
SPEEDS = ("normal", "medium", "fast")

# What inky opens to reach the panel. device/on-device.sh gives applications access to them.
DEVICE_FILES = ("/dev/spidev0.0", "/dev/gpiochip0")

SIZE = (600, 400)
MARGIN = 30
LEADING = 1.2  # The distance between lines, in font sizes.

# The panel's six inks, as the pure colors inky maps to them at saturation 0.
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)

# What each ink counts as when a photo is turned into dots of them: halfway between the pure color
# and what the panel really shows, which is what inky does for photos.
PHOTO_INKS = {
    BLACK: (0, 0, 0),
    WHITE: (208, 209, 210),
    YELLOW: (231, 222, 35),
    RED: (205, 36, 37),
    BLUE: (30, 29, 174),
    GREEN: (29, 173, 35),
}


def fingerprint(name: str) -> Image.Image:
    """Ridges around a core, whose shape and inks follow from `name`."""
    # Seeding with a string does not depend on the computer or the Python process.
    rng = random.Random(name)
    width, height = SIZE
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)

    # Bend the plane with a few long waves, so the ridges are not perfect circles.
    bend = np.zeros_like(x)
    for _ in range(5):
        angle, phase = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
        length = rng.uniform(140, 420)
        bend += length / 18 * np.sin((x * math.cos(angle) + y * math.sin(angle)) * math.tau / length + phase)

    # Turn around the core, then stretch one side of it: a little makes a whorl, a lot makes a loop.
    dx, dy = x - width * rng.uniform(0.35, 0.65), y - height * rng.uniform(0.35, 0.65)
    tilt = rng.uniform(-0.9, 0.9)
    across, along = dx * math.cos(tilt) + dy * math.sin(tilt), dy * math.cos(tilt) - dx * math.sin(tilt)
    along = np.where(along > 0, along * rng.uniform(0.1, 0.9), along)
    ridge = (np.hypot(across * rng.uniform(1.0, 1.4), along) + bend + 200) / rng.uniform(13, 17)

    # Every ridge has one ink, of the three this person has.
    inks = rng.sample((RED, YELLOW, GREEN, BLUE), 3)
    number = np.floor(ridge).astype(int)
    colors = np.array([rng.choice(inks) for _ in range(number.max() + 1)], dtype=np.uint8)
    pixels = np.where((ridge % 1 < 0.55)[..., None], colors[np.maximum(number, 0)], np.uint8(255))
    return Image.fromarray(pixels.astype(np.uint8))


def wrap(text: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Lines of whole words, except that a word wider than a line is split over several."""
    lines: list[str] = []
    for word in text.split():
        if lines and font.getlength(f"{lines[-1]} {word}") <= width:
            lines[-1] += f" {word}"
            continue
        lines.append("")
        for character in word:
            if lines[-1] and font.getlength(lines[-1] + character) > width:
                lines.append("")
            lines[-1] += character
    return lines


def layout(text: str, width: int, height: int, largest: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """The largest font in which `text` fits, and its lines, about equally long."""
    longest_word = max(text.split(), key=len, default="")
    for size in range(largest, 15, -2):
        font = ImageFont.load_default(size)
        lines = wrap(text, font, width)
        # Rather a smaller font than a split word, until it would get hard to read.
        whole = size <= 28 or font.getlength(longest_word) <= width
        if whole and len(lines) * size * LEADING <= height:
            break
    # The narrowest width that takes no extra line leaves no short last one.
    for narrower in range(width, width // 3, -10):
        narrowed = wrap(text, font, narrower)
        if len(narrowed) > len(lines) or font.getlength(longest_word) > narrower:
            break
        lines = narrowed
    return font, lines


def draw_text(image: Image.Image, text: str, box: tuple[int, int, int, int], largest: int) -> None:
    """Centers `text` in `box`, wrapped, in the largest font that fits, black on white.

    The white is an outline around a line or two, and a card behind more, where outlines get messy.
    """
    left, top, right, bottom = box
    font, lines = layout(text, right - left, bottom - top, largest)
    leading = font.size * LEADING
    x, middle = (left + right) / 2, (top + bottom) / 2

    white, black = Image.new("L", image.size), Image.new("L", image.size)
    card = len(lines) > 2
    if card:
        across = max(map(font.getlength, lines)) / 2 + 18
        down = len(lines) * leading / 2 + 8
        ImageDraw.Draw(white).rounded_rectangle((x - across, middle - down, x + across, middle + down), 18, 255)
    for index, line in enumerate(lines):
        y = middle + (index - (len(lines) - 1) / 2) * leading
        if not card:
            ImageDraw.Draw(white).text((x, y), line, 255, font=font, anchor="mm", stroke_width=9)
        ImageDraw.Draw(black).text((x, y), line, 255, font=font, anchor="mm")
    for ink, mask in ((WHITE, white), (BLACK, black)):
        # The panel has no shades, so antialiased edges would come out speckled.
        image.paste(ink, mask=mask.point(lambda value: 255 if value > 127 else 0))


def decode_photo(encoded: str) -> Image.Image:
    """The photo of a message: a JPEG in base64, that the page scaled to fit the display."""
    try:
        photo = Image.open(io.BytesIO(base64.b64decode(encoded, validate=True)), formats=["JPEG"])
        # Before decoding, because a small file can hold a huge image.
        if photo.width > SIZE[0] or photo.height > SIZE[1]:
            raise ValueError(f"an image is at most {SIZE[0]}x{SIZE[1]}")
        return photo.convert("RGB")
    except UnidentifiedImageError:
        raise ValueError("the image is not a JPEG") from None
    except Image.DecompressionBombError:
        raise ValueError(f"an image is at most {SIZE[0]}x{SIZE[1]}") from None
    except OSError as error:
        raise ValueError(f"the image is damaged: {error}") from None


def dither(photo: Image.Image) -> Image.Image:
    """The photo as dots of the six inks."""

    def palette(colors) -> list[int]:
        return [channel for color in colors for channel in color] + [0] * 3 * (256 - len(PHOTO_INKS))

    inks = Image.new("P", (1, 1))
    inks.putpalette(palette(PHOTO_INKS.values()))
    dots = photo.quantize(palette=inks, dither=Image.Dither.FLOYDSTEINBERG)
    dots.putpalette(palette(PHOTO_INKS))
    return dots.convert("RGB")


def render(text: str, sender: str, photo: Image.Image | None = None) -> Image.Image:
    width, height = SIZE
    image = fingerprint(sender)
    if photo:
        left, top = (width - photo.width) // 2, (height - photo.height) // 2
        frame = (left - 6, top - 6, left + photo.width + 5, top + photo.height + 5)
        ImageDraw.Draw(image).rectangle(frame, WHITE)
        image.paste(dither(photo), (left, top))
        # A caption at the bottom, only as high as it needs to be.
        if text:
            font, lines = layout(text, width - 2 * MARGIN, 120, 40)
            top = 345 - math.ceil(len(lines) * font.size * LEADING)
            draw_text(image, text, (MARGIN, top, width - MARGIN, 345), 40)
        draw_text(image, f"from {sender}", (MARGIN, 352, width - MARGIN, 392), 28)
        return image
    draw_text(image, text, (MARGIN, MARGIN, width - MARGIN, 285), 96)
    draw_text(image, f"from {sender}", (MARGIN, 300, width - MARGIN, height - MARGIN), 40)
    return image


def is_available() -> bool:
    """Whether applications may use the display, which a reboot of the device undoes."""
    return all(os.access(path, os.R_OK | os.W_OK) for path in DEVICE_FILES)


class NoEeprom:
    """Stands in for the I2C bus, on which inky reads the panel's type: this one is known.

    Opening the real one fails on Python 3.14 until conda-forge has smbus2 0.6.
    """

    def write_i2c_block_data(self, *_) -> None:
        raise OSError("the EEPROM is not read")


def show(image: Image.Image, speed: str) -> None:
    # Linux only, so --preview works on any computer.
    from inky.inky_e640 import Inky

    display = Inky(speed=getattr(Inky, speed.upper()), i2c_bus=NoEeprom())
    display.set_image(image, saturation=0)
    print(f"Refreshing the display at {speed} speed...")
    start = time.monotonic()
    display.show()
    print(f"Done in {time.monotonic() - start:.0f} seconds.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", nargs="?", default="Hello, World!")
    parser.add_argument("--sender", default="Celeste")
    parser.add_argument("--speed", choices=SPEEDS, default="normal", help="faster is paler")
    parser.add_argument("--preview", metavar="PNG", help="write the image to a file instead of the display")
    args = parser.parse_args()
    image = render(args.text, args.sender)
    if args.preview:
        image.save(args.preview)
    else:
        show(image, args.speed)
