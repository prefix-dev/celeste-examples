"""Shows "Hello, World!" on a Pimoroni Inky Impression 4" (Spectra 6, 600x400)."""

import argparse

from PIL import Image, ImageDraw, ImageFont

SIZE = (600, 400)

# The panel's six inks, as the pure colors inky maps to them at saturation 0.
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)


def render() -> Image.Image:
    width, height = SIZE
    image = Image.new("RGB", SIZE, WHITE)
    draw = ImageDraw.Draw(image)
    # The panel has no shades, so antialiased text would come out speckled.
    draw.fontmode = "1"

    draw.text((width / 2, 150), "Hello, World!", BLACK, ImageFont.load_default(84), anchor="mm")
    draw.text((width / 2, 235), "from Celeste", BLUE, ImageFont.load_default(40), anchor="mm")

    inks = (BLACK, RED, YELLOW, GREEN, BLUE)
    band = width // len(inks)
    for index, ink in enumerate(inks):
        draw.rectangle((index * band, height - 80, (index + 1) * band - 1, height), fill=ink)
    return image


def show(image: Image.Image) -> None:
    # Linux only, so --preview works on any computer.
    from inky.inky_e640 import Inky

    # inky.auto() would find the panel through its EEPROM, but that needs I2C as well as SPI.
    display = Inky()
    display.set_image(image, saturation=0)
    print("Refreshing the display, which takes about half a minute...")
    display.show()
    print("Done.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", metavar="PNG", help="write the image to a file instead of the display")
    args = parser.parse_args()
    if args.preview:
        render().save(args.preview)
    else:
        show(render())
