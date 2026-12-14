"""Reachy Mini's microphone, speaker and camera, which reach the device as a USB sound card and a USB
camera."""

import io
import threading
import wave
from pathlib import Path

import cv2
import numpy as np
import sounddevice

RATE = 16000  # The sound card records and plays at 16 kHz.
BLOCK = RATE // 10  # Listen in tenths of a second.


def sound_card() -> int | None:
    """The robot's sound card, or None when it is not plugged in (as in simulation)."""
    for index, device in enumerate(sounddevice.query_devices()):
        if "Reachy Mini Audio" in device["name"]:
            return index
    return None


class Ears:
    """Listens while `on` is set and hands over one utterance at a time, as a WAV recording. It ignores
    what it hears while `busy` is set, so Reachy does not answer its own voice."""

    def __init__(self, card: int, busy: threading.Event, on: threading.Event):
        self.card = card
        self.busy = busy
        self.on = on

    def utterance(self) -> bytes | None:
        """The next thing someone says, or None as soon as the microphone is switched off. The
        microphone is only open while this runs, so switched off it records nothing."""
        self.on.wait()
        with sounddevice.InputStream(device=self.card, samplerate=RATE, channels=2, dtype="float32") as stream:
            # The first second tells how loud the room is; speech is clearly louder than that.
            quiet = np.mean([loudness(stream.read(BLOCK)[0]) for _ in range(10)])
            threshold = max(3 * quiet, 0.01)
            speech, silent = [], 0
            while True:
                if not self.on.is_set():
                    return None  # Closes the microphone, dropping half an utterance.
                block = stream.read(BLOCK)[0].mean(axis=1)
                if self.busy.is_set():
                    speech, silent = [], 0
                    continue
                if loudness(block) > threshold:
                    speech.append(block)
                    silent = 0
                elif speech:
                    speech.append(block)
                    silent += 1
                # An utterance ends after 0.8 s of silence, or after 15 s.
                if speech and (silent >= 8 or len(speech) >= 150):
                    if len(speech) - silent >= 3:  # Shorter than 0.3 s is a bump, not a word.
                        return to_wav(np.concatenate(speech), RATE)
                    speech, silent = [], 0


class Mouth:
    def __init__(self, card: int):
        self.card = card

    def say(self, wav: bytes, volume: float = 1.0) -> float:
        """Starts playing a WAV recording at `volume` (0 is silent, 1 is as loud as recorded) and
        returns how many seconds it lasts."""
        samples, rate = from_wav(wav)
        # Resample to the sound card's rate, and play the same sound on both channels.
        times = np.arange(0, len(samples) / rate, 1 / RATE)
        samples = volume * np.interp(times, np.arange(len(samples)) / rate, samples).astype("float32")
        sounddevice.play(np.column_stack([samples, samples]), RATE, device=self.card)
        return len(samples) / RATE

    def wait(self) -> None:
        sounddevice.wait()


class Eyes:
    """The camera in Reachy's head, found by its name."""

    def __init__(self):
        self.camera = next(
            (int(path.parent.name.removeprefix("video"))
             for path in sorted(Path("/sys/class/video4linux").glob("video*/name"))
             if "Reachy" in path.read_text()),
            None,
        )

    def look(self) -> bytes | None:
        """What Reachy sees right now, as a JPEG 640 pixels wide, or None without a camera."""
        if self.camera is None:
            return None
        capture = cv2.VideoCapture(self.camera, cv2.CAP_V4L2)
        try:
            for _ in range(5):  # The first frames after opening are often dark.
                ok, frame = capture.read()
            if not ok:
                return None
        finally:
            capture.release()
        frame = cv2.resize(frame, (640, 640 * frame.shape[0] // frame.shape[1]))
        return cv2.imencode(".jpg", frame)[1].tobytes()


def loudness(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(samples**2)))


def to_wav(samples: np.ndarray, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def from_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as file:
        frames = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype("float32") / 32767
        return frames.reshape(-1, file.getnchannels()).mean(axis=1), file.getframerate()
