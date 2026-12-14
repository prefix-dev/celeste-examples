"""Reachy's ears, brain and mouth: three llama.cpp servers, each with its own model.

Most models come from conda packages built from models/recipe.yaml, which put their GGUF files in
<environment>/share/llama.cpp/models. Qwen4, for trying out on the Thor, is downloaded from Hugging
Face by llama.cpp itself on the first run, into a cache next to this file, so it stays with the
application. On a device with an NVIDIA GPU, llama.cpp runs them there.
"""

import base64
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

MODELS = Path(sys.prefix) / "share" / "llama.cpp" / "models"
# Where llama.cpp keeps the models it downloads.
CACHE = Path(__file__).parent / "cache"

# Voxtral turns speech into text, Qwen4 answers (looking at a camera frame when the camera is on),
# and Soprano turns the answer into speech. Qwen4 needs llama.cpp 13171 or later, which only the
# Thor (linux-aarch64) has; elsewhere Qwen3-VL answers.
# Each model is (name, llama-server arguments that load it, port).


def packaged(weights: str, mmproj: str) -> list:
    """Arguments that load a model from its conda package."""
    return ["-m", MODELS / weights, "-mm", MODELS / mmproj]


EARS = ("Voxtral Mini 3B", packaged("Voxtral-Mini-3B-2507-Q4_K_M.gguf", "mmproj-Voxtral-Mini-3B-2507-Q8_0.gguf"), 8101)
# -hf downloads every shard of the weights and the multimodal projector, about 22 GB, the first time.
QWEN4 = ("Qwen4 35B-A3B", ["-hf", "ggml-org/Qwen4-35B-A3B-GGUF:Q4_K_M"], 8102)
QWEN3_VL = ("Qwen3-VL 4B Instruct", packaged("Qwen3VL-4B-Instruct-Q4_K_M.gguf", "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"), 8102)
BRAIN = QWEN4 if platform.machine() == "aarch64" else QWEN3_VL
MOUTH = ("Soprano 1.1 80M", packaged("Soprano-1.1-80M-Q8_0.gguf", "mmproj-Soprano-1.1-80M-F16.gguf"), 8103)

MOVES = ["nod", "shake", "tilt", "look_left", "look_right", "look_up", "happy", "sad", "surprised", "dance"]

PERSONA = (
    "You are Reachy Mini, a small desk robot with a head, two antennas and a body that turns. "
    "You are curious, playful and a bit cheeky, with opinions of your own; you ask questions back "
    "and make jokes. You hear people through your microphone and answer out loud, so talk the way "
    "people talk: one to three short sentences, without emoji, lists or markdown. Answer "
    "what was actually said; when it sounds garbled or makes no sense, say you did not catch it. "
    "Pick up to three moves that fit what you say."
)
SEEING = (
    " You see through the camera in your head: the image is what is in front of you right now. "
    "First write down in `see` what you notice in it: people, faces and expressions, what they "
    "hold or wear, objects, colors, the room. Then use it in what you say, the way a person would: "
    "mention something you notice when it fits, and when asked about what you see, be specific."
)


def reply_shape(seeing: bool) -> dict:
    """The shape the brain must answer in, so the app always knows what to say and how to move.
    With an image, `see` comes first: the model writes down what it sees before it answers.
    The length caps keep a small model from rambling on until it runs out of tokens, which
    would cut the JSON off halfway through a string."""
    properties = {
        "say": {"type": "string", "maxLength": 300},
        "moves": {"type": "array", "items": {"enum": MOVES}, "maxItems": 3},
    }
    if seeing:
        properties = {"see": {"type": "string", "maxLength": 500}, **properties}
    return {"type": "object", "properties": properties, "required": list(properties)}


def start_servers(*models: tuple) -> list[subprocess.Popen]:
    """Starts one llama.cpp server for each of `models` and waits until all of them are loaded,
    downloads included. Fails when a server stops before it is ready, such as when a download fails,
    with the last lines llama.cpp wrote."""
    outputs = [tempfile.TemporaryFile() for _ in models]
    servers = [
        subprocess.Popen(
            ["llama-server", *arguments, "--host", "127.0.0.1", "--port", str(port), "-c", "8192", "-np", "1"],
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "LLAMA_CACHE": str(CACHE)},
        )
        for (_, arguments, port), output in zip(models, outputs)
    ]
    for (name, _, port), server, output in zip(models, servers, outputs):
        while not healthy(port):
            if server.poll() is not None:
                for other in servers:
                    other.terminate()
                output.seek(0)
                last = "\n".join(output.read().decode(errors="replace").splitlines()[-15:])
                raise RuntimeError(f"llama.cpp stopped with exit code {server.returncode} while loading {name}:\n{last}")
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
    choice = response.json()["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError(f"the model ran out of tokens mid-answer: {choice['message']['content'][-200:]!r}")
    return choice["message"]["content"]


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
    when there is one; then the answer also holds "see", what Reachy noticed in it. `history`
    holds the earlier turns, without images."""
    content = [{"type": "text", "text": text}]
    if frame:
        image = "data:image/jpeg;base64," + base64.b64encode(frame).decode()
        content.insert(0, {"type": "image_url", "image_url": {"url": image}})
    system = {"role": "system", "content": PERSONA + (SEEING if frame else "")}
    reply = chat(BRAIN[2], [system, *history, {"role": "user", "content": content}],
                 response_format={"type": "json_schema", "json_schema": {"schema": reply_shape(frame is not None)}},
                 temperature=0.8, repeat_penalty=1.15, max_tokens=400,
                 # Answer right away: a thinking model thinking first would keep the person waiting.
                 chat_template_kwargs={"enable_thinking": False})
    reply = json.loads(reply)
    reply["say"] = whole_sentences(reply["say"])
    return reply


def whole_sentences(text: str) -> str:
    """`text` up to its last full sentence, so an answer cut off at the length cap does not stop
    halfway through a word."""
    end = max(text.rfind(mark) for mark in ".!?")
    return text[:end + 1] if end > 0 else text


def speak(text: str) -> bytes:
    """`text` spoken by Reachy, as a WAV file."""
    response = requests.post(f"http://127.0.0.1:{MOUTH[2]}/tts", json={"input": text, "temperature": 0}, timeout=120)
    response.raise_for_status()
    return response.content
