"""Reachy's ears, brain and mouth: three llama.cpp servers, each with a model from a conda package.

The packages come from models/recipe.yaml and put their GGUF files in
<environment>/share/llama.cpp/models. On a device with an NVIDIA GPU, llama.cpp runs them there.
"""

import base64
import json
import subprocess
import sys
import time
from pathlib import Path

import requests

MODELS = Path(sys.prefix) / "share" / "llama.cpp" / "models"

# Voxtral turns speech into text, Qwen3-VL answers (looking at a camera frame when Reachy's eyes
# are open), and Soprano turns the answer into speech.
EARS = ("Voxtral-Mini-3B-2507-Q4_K_M.gguf", "mmproj-Voxtral-Mini-3B-2507-Q8_0.gguf", 8101)
BRAIN = ("Qwen3VL-4B-Instruct-Q4_K_M.gguf", "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf", 8102)
MOUTH = ("Soprano-1.1-80M-Q8_0.gguf", "mmproj-Soprano-1.1-80M-F16.gguf", 8103)

MOVES = ["nod", "shake", "tilt", "look_left", "look_right", "look_up", "happy", "sad", "surprised", "dance"]

PERSONA = (
    "You are Reachy Mini, a small, curious and cheerful desk robot with a head, two antennas "
    "and a body that turns. You hear people through your microphone and answer out loud, so "
    "keep answers to one or two short, warm sentences of plain text, without emoji or lists. "
    "Pick up to three moves that fit what you say."
)
SEEING = " You see through the camera in your head: the image is what is in front of you right now."

# The brain must answer in this shape, so the app always knows what to say and how to move.
REPLY = {
    "type": "object",
    "properties": {
        "say": {"type": "string"},
        "moves": {"type": "array", "items": {"enum": MOVES}, "maxItems": 3},
    },
    "required": ["say", "moves"],
}


def start_servers(*models: tuple) -> list[subprocess.Popen]:
    """Starts one llama.cpp server for each of `models` and waits until all of them are loaded."""
    servers = [
        subprocess.Popen(
            ["llama-server", "-m", MODELS / weights, "-mm", MODELS / mmproj,
             "--host", "127.0.0.1", "--port", str(port), "-c", "8192", "-np", "1"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for weights, mmproj, port in models
    ]
    for _, _, port in models:
        while not healthy(port):
            time.sleep(1)
    return servers


def healthy(port: int) -> bool:
    try:
        return requests.get(f"http://127.0.0.1:{port}/health", timeout=1).ok
    except requests.ConnectionError:
        return False


def chat(port: int, messages: list, **options) -> str:
    response = requests.post(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        json={"messages": messages, **options},
        timeout=120,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def hear(wav: bytes) -> str:
    """The words spoken in a WAV recording."""
    audio = {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}}
    system = (
        "You are a speech-to-text engine. Write down exactly the words spoken in the audio and "
        "nothing else; never answer them. The listener is a robot called Reachy."
    )
    return chat(EARS[2], [{"role": "system", "content": system}, {"role": "user", "content": [audio]}],
                temperature=0, max_tokens=200).strip()


def think(history: list, text: str, frame: bytes | None) -> dict:
    """Reachy's answer to `text` as {"say": ..., "moves": [...]}, looking at `frame`, a JPEG,
    when there is one. `history` holds the earlier turns, without images."""
    content = [{"type": "text", "text": text}]
    if frame:
        image = "data:image/jpeg;base64," + base64.b64encode(frame).decode()
        content.insert(0, {"type": "image_url", "image_url": {"url": image}})
    system = {"role": "system", "content": PERSONA + (SEEING if frame else "")}
    reply = chat(BRAIN[2], [system, *history, {"role": "user", "content": content}],
                 response_format={"type": "json_schema", "json_schema": {"schema": REPLY}},
                 temperature=0.7, max_tokens=200)
    return json.loads(reply)


def speak(text: str) -> bytes:
    """`text` spoken by Reachy, as a WAV file."""
    response = requests.post(f"http://127.0.0.1:{MOUTH[2]}/tts", json={"input": text, "temperature": 0}, timeout=120)
    response.raise_for_status()
    return response.content
