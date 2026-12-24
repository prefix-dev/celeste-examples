"""Works out what is above a place, and draws it for a Pimoroni Inky Impression 4" (Spectra 6, 600x400)."""

import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import sources
from sources import Feed, Figures, Stars, Track, Weather

# The slowest has the best colors; faster ones are paler, most of all in blue and green.
SPEEDS = ("normal", "medium", "fast")

# What inky opens to reach the panel.
DEVICE_FILES = ("/dev/spidev0.0", "/dev/gpiochip0")

SIZE = (600, 400)
CENTER, RADIUS = 200, 192  # Of the circle of sky.
FONT = f"{sys.prefix}/fonts/Ubuntu-M.ttf"  # From the package font-ttf-ubuntu.

# The panel's six inks, as the pure colors inky maps to them at saturation 0.
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)


@dataclass(frozen=True)
class Place:
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class View:
    """Everything a chart shows. What a source could not give is None."""

    place: Place
    field: float  # The field of view, in degrees across.
    when: float
    turn: np.ndarray  # From the axes of the star catalogue to east, north and up.
    stars: Stars | None
    figures: Figures | None
    bodies: dict[str, np.ndarray] | None  # In kilometers east, north and up.
    station: np.ndarray | None
    station_track: np.ndarray | None
    weather: Weather | None
    problems: list[str]


def earth_turn(when: float) -> np.ndarray:
    """From the axes of the star catalogue, those of the year 2000, to axes that turn with the Earth."""
    days = when / 86400 + 2440587.5 - 2451545
    centuries = days / 36525

    def about(axis: int, angle: float) -> np.ndarray:
        cos, sin = math.cos(angle), math.sin(angle)
        matrix = np.eye(3)
        first, second = (axis + 1) % 3, (axis + 2) % 3
        matrix[first, first] = matrix[second, second] = cos
        matrix[first, second], matrix[second, first] = sin, -sin
        return matrix

    # The Earth's axis itself moves too, by a third of a degree since 2000.
    zeta = (2306.2181 * centuries + 0.30188 * centuries**2) / 3600
    z = (2306.2181 * centuries + 1.09468 * centuries**2) / 3600
    theta = (2004.3109 * centuries - 0.42665 * centuries**2) / 3600
    sidereal = (280.46061837 + 360.98564736629 * days) % 360
    precession = about(2, math.radians(-z)) @ about(1, math.radians(theta)) @ about(2, math.radians(-zeta))
    return about(2, math.radians(sidereal)) @ precession


def horizon(place: Place) -> np.ndarray:
    """From axes that turn with the Earth to east, north and up at a place."""
    latitude, longitude = math.radians(place.latitude), math.radians(place.longitude)
    sin, cos = math.sin(latitude), math.cos(latitude)
    east = (-math.sin(longitude), math.cos(longitude), 0)
    up = (cos * math.cos(longitude), cos * math.sin(longitude), sin)
    north = (-sin * math.cos(longitude), -sin * math.sin(longitude), cos)
    return np.array([east, north, up])


star_feed = Feed("NASA HEASARC", sources.fetch_stars, keep=6)
figure_feed = Feed("jsDelivr", sources.fetch_figures)
body_feed = Feed("JPL Horizons", sources.fetch_bodies)
station_feed = Feed("wheretheiss.at", sources.fetch_space_station)
weather_feed = Feed("Open-Meteo", sources.fetch_weather, keep=6)
FEEDS = (star_feed, figure_feed, body_feed, station_feed, weather_feed)


def look_up(place: Place, field: float, when: float) -> View:
    to_earth, to_horizon = earth_turn(when), horizon(place)
    turn = to_horizon @ to_earth
    center = turn[2]  # What is straight up, in the axes of the catalogue.

    # The narrower the view, the fainter the stars, so there are always about as many.
    faintest = 4.8 + 4 * math.log10(180 / field)
    # Some sky around the view, so the Earth can turn for a while before new stars are needed.
    margin = max(3, field / 10)

    def has_view(stars: Stars) -> bool:
        away = math.degrees(math.acos(np.clip(stars.center @ center, -1, 1)))
        return stars.faintest == faintest and away + field / 2 <= stars.radius

    def is_current(weather: Weather) -> bool:
        here = (weather.latitude, weather.longitude) == (place.latitude, place.longitude)
        return here and 0 <= when - weather.fetched_at < 15 * 60

    with ThreadPoolExecutor() as pool:
        stars = pool.submit(star_feed.get, has_view, center, field / 2 + margin, faintest)
        figures = pool.submit(figure_feed.get, lambda _: True)
        bodies = pool.submit(body_feed.get, lambda tracks: tracks["Sun"].covers(when), when)
        # Four minutes ahead, for the line it is about to follow.
        station = pool.submit(station_feed.get, lambda track: track.covers(when) and track.covers(when + 240), when)
        weather = pool.submit(weather_feed.get, is_current, place.latitude, place.longitude, when)

    here = sources.on_earth(place.latitude, place.longitude, 0)
    tracks: dict[str, Track] | None = bodies.result()
    track: Track | None = station.result()
    return View(
        place,
        field,
        when,
        turn,
        stars.result(),
        figures.result(),
        tracks and {name: to_horizon @ (to_earth @ body.at(when) - here) for name, body in tracks.items()},
        None if track is None else to_horizon @ (track.at(when) - here),
        None if track is None else (track.positions[track.times >= when] - here) @ to_horizon.T,
        weather.result(),
        [feed.problem for feed in FEEDS if feed.problem],
    )


class Sky:
    """The circle of sky, with north at the top and, because you look up, east on the left."""

    def __init__(self, field: float) -> None:
        self.field = field
        self.image = Image.new("RGB", (2 * CENTER, 2 * CENTER), BLACK)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.fontmode = "1"  # The panel has no shades, so antialiased text would come out speckled.
        self.taken: list[tuple[float, float, float, float]] = []

    def keep_free(self, at: np.ndarray, radius: float) -> None:
        """Lets no label cover what is drawn here."""
        x, y = at
        self.taken.append((x - radius, y - radius, x + radius, y + radius))

    def project(self, vectors: np.ndarray) -> np.ndarray:
        """Pixels of directions, in a projection that keeps the shapes of constellations."""
        unit = vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)
        scale = RADIUS / math.tan(math.radians(self.field / 4)) / np.maximum(1 + unit[..., 2:], 1e-6)
        return CENTER - unit[..., :2] * scale

    def shows(self, vector: np.ndarray, inset: float = 0) -> bool:
        return math.dist(self.project(vector), (CENTER, CENTER)) < RADIUS - inset

    def disc(self, at: np.ndarray, radius: float, ink: tuple) -> None:
        x, y = at
        if radius < 1:
            self.draw.point((round(x), round(y)), ink)
        else:
            self.draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ink)

    def dots(self, start: np.ndarray, end: np.ndarray, spacing: float, radius: float, ink: tuple) -> None:
        for step in np.arange(0, math.dist(start, end), spacing):
            self.disc(start + (end - start) * step / math.dist(start, end), radius, ink)

    def label(self, at: np.ndarray, text: str, ink: tuple, size: int, away: float = 0) -> None:
        """Writes next to a point `away` pixels from it, or centered on it; not over another label."""
        font = ImageFont.truetype(FONT, size)
        x, y = at
        # To the right, unless that is outside the circle.
        spots = [((x + away, y), "lm"), ((x - away, y), "rm"), ((x, y + away), "mt")] if away else [((x, y), "mm")]
        for spot, anchor in spots:
            left, top, right, bottom = box = self.draw.textbbox(spot, text, font=font, anchor=anchor)
            corners = [(left, top), (right, top), (left, bottom), (right, bottom)]
            inside = all(math.dist(corner, (CENTER, CENTER)) < RADIUS - 3 for corner in corners)
            free = all(right < a or left > c or bottom < b or top > d for a, b, c, d in self.taken)
            if inside and free:
                self.taken.append(box)
                self.draw.rectangle((left - 1, top - 1, right + 1, bottom + 1), fill=BLACK)
                self.draw.text(spot, text, ink, font=font, anchor=anchor)
                return

    def moon(self, moon: np.ndarray, sun: np.ndarray, radius: int) -> None:
        """The Moon, much too large, but lit from where the Sun is."""
        at = self.project(moon)
        toward_sun = (sun - moon) / np.linalg.norm(sun - moon)
        toward_moon = moon / np.linalg.norm(moon)
        facing = -toward_sun @ toward_moon
        side = self.project(toward_moon + 1e-4 * (toward_sun + facing * toward_moon)) - at
        side /= np.linalg.norm(side)
        for y in range(-radius, radius + 1):
            for x in range(-radius, radius + 1):
                height = 1 - (x * x + y * y) / radius**2
                if height < 0:
                    continue
                lit = (x * side[0] + y * side[1]) / radius * math.sqrt(1 - facing**2) + math.sqrt(height) * facing > 0
                self.draw.point((round(at[0]) + x, round(at[1]) + y), WHITE if lit else BLUE)


def moon_lit(moon: np.ndarray, sun: np.ndarray) -> float:
    """The part of the Moon that is lit, from 0 to 1."""
    toward_sun = sun - moon
    return (1 - moon @ toward_sun / np.linalg.norm(moon) / np.linalg.norm(toward_sun)) / 2


def height(vector: np.ndarray) -> float:
    """Degrees above the horizon."""
    return math.degrees(math.asin(vector[2] / np.linalg.norm(vector)))


def draw_sky(view: View) -> Image.Image:
    sky = Sky(view.field)
    names: list[tuple[str, np.ndarray]] = []
    if view.figures:
        for line in view.figures.lines:
            line = line @ view.turn.T
            points = sky.project(line)
            for index in range(len(line) - 1):
                # Far below the horizon the projection stretches without end.
                if min(line[index, 2], line[index + 1, 2]) > -0.5:
                    sky.dots(points[index], points[index + 1], 4, 0, WHITE)
        names = [(name, view.turn @ direction) for name, direction in view.figures.names]

    if view.stars:
        star_points = sky.project(view.stars.direction @ view.turn.T)
        inside = np.hypot(*(star_points - CENTER).T) < RADIUS
        # The brightest first, so those get their name.
        order = [index for index in np.argsort(view.stars.magnitude) if inside[index]]
        for index in order:
            color = view.stars.color[index]
            ink = RED if color > 1.4 else YELLOW if color > 0.8 else WHITE
            size = (view.stars.faintest - view.stars.magnitude[index]) * 0.75
            sky.disc(star_points[index], min(size, 5), ink)

    if view.bodies:
        shown = {name: body for name, body in view.bodies.items() if sky.shows(body)}
        for body in shown.values():
            sky.keep_free(sky.project(body), 11)
        for name, body in shown.items():
            at = sky.project(body)
            if name == "Moon":
                sky.moon(body, view.bodies["Sun"], 11)
            else:
                sky.disc(at, 13 if name == "Sun" else 6, RED if name == "Mars" else YELLOW)
            sky.label(at, name, YELLOW, 17, away=17)

    if view.station is not None and view.station[2] > 0:
        track = view.station_track[view.station_track[:, 2] > 0]
        points = sky.project(np.vstack([view.station, track]))
        for start, end in zip(points, points[1:]):
            sky.dots(start, end, 7, 1.5, RED)
        if sky.shows(view.station):
            sky.disc(points[0], 6, RED)
            sky.keep_free(points[0], 6)
            sky.label(points[0], "Space station", RED, 17, away=11)

    if view.stars and view.figures:
        named = [index for index in order if int(view.stars.hip[index]) in view.figures.stars]
        for index in named[:12]:
            sky.label(star_points[index], view.figures.stars[int(view.stars.hip[index])], WHITE, 14, away=8)
    for name, direction in names:
        if sky.shows(direction, inset=10):
            sky.label(sky.project(direction), name, GREEN, 14)
    return sky.image


def draw_chart(view: View) -> Image.Image:
    # All black, so the edge of the sky does not burn into the panel.
    image = Image.new("RGB", SIZE, BLACK)
    circle = Image.new("1", (2 * CENTER, 2 * CENTER))
    ring = (CENTER - RADIUS, CENTER - RADIUS, CENTER + RADIUS, CENTER + RADIUS)
    ImageDraw.Draw(circle).ellipse(ring, fill=1)
    image.paste(draw_sky(view), (0, 0), circle)

    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    for letter, x, y in (("N", 200, 8), ("S", 200, 392), ("E", 8, 200), ("W", 392, 200)):
        draw.ellipse((x - 13, y - 13, x + 13, y + 13), fill=BLACK)
        draw.text((x, y), letter, WHITE, ImageFont.truetype(FONT, 18), anchor="mm")
    draw_facts(draw, view)
    return image


def draw_facts(draw: ImageDraw.ImageDraw, view: View) -> None:
    left, right, y = 412, SIZE[0] - 10, 12

    def write(text: str, size: int, ink: tuple = WHITE, gap: int = 6) -> None:
        nonlocal y
        while size > 12 and ImageFont.truetype(FONT, size).getlength(text) > right - left:
            size -= 1
        font = ImageFont.truetype(FONT, size)
        while text and font.getlength(text) > right - left:
            text = text[:-1]
        draw.text((left, y), text, ink, font=font)
        y += size + gap

    offset = timezone(timedelta(seconds=view.weather.utc_offset)) if view.weather else UTC
    local = datetime.fromtimestamp(view.when, offset)
    place = view.place
    write(place.name, 26)
    write(f"{local:%H:%M}" + ("" if view.weather else " UTC"), 50, gap=10)
    write(f"{local:%a} {local.day} {local:%B %Y}", 16)
    write(
        f"{abs(place.latitude):.2f}° {'N' if place.latitude >= 0 else 'S'}, "
        f"{abs(place.longitude):.2f}° {'E' if place.longitude >= 0 else 'W'}",
        16,
    )
    write(f"{view.field:g}° field of view", 16, gap=10)
    draw.line((left, y, right, y), WHITE)
    y += 9

    if view.bodies:
        sun = height(view.bodies["Sun"])
        write("Day" if sun > -0.8 else "Twilight" if sun > -18 else "Night", 18, RED if sun > -0.8 else WHITE)
    if view.weather:
        write(f"{view.weather.clouds}% clouds", 16)
    if view.bodies:
        lit = moon_lit(view.bodies["Moon"], view.bodies["Sun"])
        write(f"Moon {lit:.0%} lit", 16)
        planets = [name for name, body in view.bodies.items() if name not in ("Sun", "Moon") and body[2] > 0]
        write("Planets up:" if planets else "No planets up", 16, gap=4)
        for index in range(0, len(planets), 2):
            write(", ".join(planets[index : index + 2]), 16, YELLOW, gap=4)
    y += 4
    if view.station is not None:
        up = view.station[2] > 0
        distance = f"{np.linalg.norm(view.station):,.0f} km"
        write(f"Space station {'up,' if up else 'at'}", 16, RED if up else WHITE, gap=3)
        write(distance, 16, RED if up else WHITE)
    if view.problems:
        write("No answer from", 14, RED, gap=2)
        for problem in view.problems:
            write(problem.partition(":")[0], 14, RED, gap=2)


def is_available() -> bool:
    """Whether applications may use the display, which prefix-os allows since 24 December 2026."""
    return all(os.access(path, os.R_OK | os.W_OK) for path in DEVICE_FILES)


class NoEeprom:
    """Stands in for the I2C bus, on which inky reads the panel's type: this one is known.

    Opening the real one fails on Python 3.14 until conda-forge has smbus2 0.6.
    """

    def write_i2c_block_data(self, *_) -> None:
        raise OSError("the EEPROM is not read")


def show(image: Image.Image, speed: str) -> None:
    # Linux only, so the chart can be drawn on any computer.
    from inky.inky_e640 import Inky

    display = Inky(speed=getattr(Inky, speed.upper()), i2c_bus=NoEeprom())
    display.set_image(image, saturation=0)
    start = time.monotonic()
    display.show()
    print(f"Refreshed the display in {time.monotonic() - start:.0f} seconds.")
