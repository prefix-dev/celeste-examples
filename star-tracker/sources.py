"""What the star tracker gets from the internet. None of these APIs needs a key."""

import base64
import json
import threading
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np

HEASARC = "https://heasarc.gsfc.nasa.gov/xamin/vo/tap/sync"
HORIZONS = "https://ssd.jpl.nasa.gov/api/horizons.api"
SPACE_STATION = "https://api.wheretheiss.at/v1/satellites/25544/positions"
WEATHER = "https://api.open-meteo.com/v1/forecast"
PLACES = "https://geocoding-api.open-meteo.com/v1/search"
CONSTELLATIONS = "https://cdn.jsdelivr.net/gh/ofrohn/d3-celestial@v0.7.32/data"

# What Horizons calls the bodies you can see without a telescope.
BODIES = {"Sun": 10, "Moon": 301, "Mercury": 199, "Venus": 299, "Mars": 499, "Jupiter": 599, "Saturn": 699}

# What goes wrong when a server is unreachable or answers something else than expected.
FAILURES = (OSError, HTTPException, ValueError, KeyError, ET.ParseError)


def get(url: str, **params: object) -> bytes:
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={"User-Agent": "celeste-examples star-tracker"})
    with urlopen(request, timeout=15) as response:
        return response.read()


def directions(ra: np.ndarray, dec: np.ndarray) -> np.ndarray:
    """Unit vectors towards positions in degrees, one per row."""
    ra, dec = np.radians(ra), np.radians(dec)
    return np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)], axis=-1)


class Feed[T]:
    """The last answers of one source, so it is only asked for what they do not cover."""

    def __init__(self, name: str, fetch: Callable[..., T], keep: int = 1) -> None:
        self.name, self.fetch = name, fetch
        self.answers: deque[T] = deque(maxlen=keep)
        self.problem: str | None = None
        self.lock = threading.Lock()

    def get(self, usable: Callable[[T], bool], *args: object) -> T | None:
        """An answer that is `usable`, fetched with `args` when there is none yet."""
        with self.lock:
            for answer in self.answers:
                if usable(answer):
                    self.problem = None
                    return answer
            try:
                answer = self.fetch(*args)
            except FAILURES as error:
                self.problem = f"{self.name}: {error or type(error).__name__}"
                print(f"No answer from {self.problem}")
                return None
            self.problem = None
            self.answers.appendleft(answer)
            return answer


@dataclass(frozen=True)
class Stars:
    """The stars down to a magnitude in a circle on the sky, whose center and radius are in degrees."""

    center: np.ndarray
    radius: float
    faintest: float
    hip: np.ndarray
    direction: np.ndarray
    magnitude: np.ndarray
    color: np.ndarray  # B-V: below 0 is blue, above 1.4 is red.


def fetch_stars(center: np.ndarray, radius: float, faintest: float) -> Stars:
    ra, dec = np.degrees(np.arctan2(center[1], center[0])) % 360, np.degrees(np.arcsin(center[2]))
    query = f"SELECT hip_number, ra, dec, vmag, bv_color FROM hipparcos WHERE vmag < {faintest:.2f}"
    if radius <= 90:
        query += f" AND 1=CONTAINS(POINT('ICRS',ra,dec),CIRCLE('ICRS',{ra:.4f},{dec:.4f},{radius:.2f}))"
    else:
        # HEASARC takes no larger circles, and there are few stars this bright.
        radius = 180
    answer = ET.fromstring(get(HEASARC, REQUEST="doQuery", LANG="ADQL", QUERY=query))
    encoded = answer.findtext(".//{*}STREAM")
    if not encoded:
        raise ValueError(answer.findtext(".//{*}INFO") or "an answer without stars")
    row = np.dtype([("hip", ">i4"), ("ra", ">f8"), ("dec", ">f8"), ("magnitude", ">f8"), ("color", ">f8")])
    rows = np.frombuffer(base64.b64decode(encoded), row)
    return Stars(
        center, radius, faintest, rows["hip"], directions(rows["ra"], rows["dec"]), rows["magnitude"], rows["color"]
    )


@dataclass(frozen=True)
class Figures:
    """The constellations, and the stars that have a name."""

    lines: list[np.ndarray]
    names: list[tuple[str, np.ndarray]]  # The most prominent first.
    stars: dict[int, str]  # By Hipparcos number.


def fetch_figures() -> Figures:
    lines = json.loads(get(f"{CONSTELLATIONS}/constellations.lines.json"))["features"]
    names = json.loads(get(f"{CONSTELLATIONS}/constellations.json"))["features"]
    stars = json.loads(get(f"{CONSTELLATIONS}/starnames.json"))
    names.sort(key=lambda feature: feature["properties"]["rank"])
    return Figures(
        [directions(*np.array(line).T) for feature in lines for line in feature["geometry"]["coordinates"]],
        [(name["properties"]["name"], directions(*np.array(name["geometry"]["coordinates"]))) for name in names],
        {int(number): star["name"] for number, star in stars.items() if star["name"]},
    )


@dataclass(frozen=True)
class Track:
    """Where something is over time, in kilometers from the center of the Earth."""

    times: np.ndarray
    positions: np.ndarray

    def covers(self, when: float) -> bool:
        return self.times[0] <= when <= self.times[-1]

    def at(self, when: float) -> np.ndarray:
        return np.array([np.interp(when, self.times, axis) for axis in self.positions.T])


def fetch_bodies(when: float) -> dict[str, Track]:
    """The coming day of the Sun, the Moon and the planets, in the axes of the star catalogue."""
    start = datetime.fromtimestamp(when, UTC).replace(minute=0, second=0, microsecond=0)
    times = start.timestamp() + 3600 * np.arange(25)
    tracks = {}
    # One after the other, because Horizons asks for no more than one request at a time.
    for name, number in BODIES.items():
        answer = get(
            HORIZONS,
            format="text",
            COMMAND=f"'{number}'",
            EPHEM_TYPE="VECTORS",
            CENTER="'500@399'",
            START_TIME=f"'{start:%Y-%m-%d %H:%M}'",
            STOP_TIME=f"'{start + timedelta(hours=24):%Y-%m-%d %H:%M}'",
            STEP_SIZE="'1h'",
            REF_PLANE="FRAME",
            VEC_TABLE="1",
            VEC_CORR="LT",
            OUT_UNITS="KM-S",
            CSV_FORMAT="YES",
            OBJ_DATA="NO",
        ).decode()
        _, found, table = answer.partition("$$SOE\n")
        if not found:
            raise ValueError(answer.strip().splitlines()[-1] if answer.strip() else "an empty answer")
        rows = [line.split(",")[2:5] for line in table.partition("$$EOE")[0].splitlines()]
        tracks[name] = Track(times, np.array(rows, dtype=float).reshape(len(times), 3))
    return tracks


def on_earth(latitude: float, longitude: float, altitude: float) -> np.ndarray:
    """Kilometers from the center of the Earth, which is a little flat, in axes that turn with it."""
    latitude, longitude = np.radians(latitude), np.radians(longitude)
    flat = 0.00669438
    normal = 6378.137 / np.sqrt(1 - flat * np.sin(latitude) ** 2)
    across = (normal + altitude) * np.cos(latitude)
    up = (normal * (1 - flat) + altitude) * np.sin(latitude)
    return np.array([across * np.cos(longitude), across * np.sin(longitude), up])


def fetch_space_station(when: float) -> Track:
    """The next minutes of the International Space Station, in axes that turn with the Earth."""
    times = [int(when) + 60 * minute for minute in range(-1, 9)]
    points = json.loads(get(SPACE_STATION, timestamps=",".join(map(str, times)), units="kilometers"))
    positions = [on_earth(point["latitude"], point["longitude"], point["altitude"]) for point in points]
    return Track(np.array([point["timestamp"] for point in points], dtype=float), np.array(positions))


@dataclass(frozen=True)
class Weather:
    latitude: float
    longitude: float
    fetched_at: float
    clouds: int  # Percent of the sky.
    utc_offset: int  # In seconds.


def fetch_weather(latitude: float, longitude: float, when: float) -> Weather:
    answer = json.loads(get(WEATHER, latitude=latitude, longitude=longitude, current="cloud_cover", timezone="auto"))
    return Weather(latitude, longitude, when, round(answer["current"]["cloud_cover"]), answer["utc_offset_seconds"])


def find_places(name: str) -> list[dict]:
    """Places called `name`, the best match first."""
    found = json.loads(get(PLACES, name=name, count=6)).get("results", [])
    return [
        {
            "name": place["name"],
            "region": ", ".join(filter(None, (place.get("admin1"), place.get("country")))),
            "latitude": round(place["latitude"], 4),
            "longitude": round(place["longitude"], 4),
        }
        for place in found
    ]
