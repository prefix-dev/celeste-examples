"""Talk to Reachy Mini.

Reachy listens all the time through its microphone, answers out loud through its speaker, and moves
while it talks. With the camera on it looks through it before it answers. A page on 127.0.0.1:8080
shows the conversation, switches the camera and the microphone on and off, sets how loud Reachy talks, and takes typed
messages too.

`python app.py --sim` runs a MuJoCo simulation of the robot instead, for a computer without one;
there you type to Reachy and read its answers.
"""

import os
import queue
import random
import signal
import sys
import threading
import time

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import llm
import robot
import senses

SIM = "--sim" in sys.argv

inbox: queue.Queue[str] = queue.Queue()  # What people said or typed, in order.
busy = threading.Event()  # Set while Reachy thinks and talks, so it does not hear itself.
log: list[dict] = []  # The conversation, as the page shows it.
microphone = threading.Event()  # Set while the microphone is on.
# The camera and the microphone are True (on), False (off) or None (the robot has none).
# The volume goes from 0 (silent) to 100 (as loud as the voice comes out), or is None without a speaker.
state = {"ready": False, "camera": None, "microphone": None, "volume": None, "doing": "starting up"}


def note(**event) -> None:
    log.append({"id": len(log), **event})


def listen(ears: senses.Ears) -> None:
    while True:
        wav = ears.utterance()
        if wav is None:
            continue  # The microphone was switched off.
        busy.set()
        state["doing"] = "listening"
        text = llm.hear(wav)
        busy.clear()
        if text:
            inbox.put(text)


def converse(body: robot.Robot, mouth: senses.Mouth | None, eyes: senses.Eyes) -> None:
    history = []
    while True:
        state["doing"] = "waiting for you"
        try:
            text = inbox.get(timeout=random.uniform(3, 6))
        except queue.Empty:
            # Idle: look around a little, unless someone is talking and the ears are working on it.
            if not busy.is_set():
                body.glance()
            continue
        busy.set()
        note(who="you", text=text)
        try:
            history = answer(body, mouth, eyes, history, text)
        except Exception as error:
            note(who="reachy", text=f"Oops, something went wrong: {error}", moves=["sad"])
        time.sleep(0.3)  # Let the room go quiet before listening again.
        busy.clear()


def answer(body: robot.Robot, mouth: senses.Mouth | None, eyes: senses.Eyes, history: list, text: str) -> list:
    """Looks (with the camera on), thinks, and answers out loud while moving. Returns the
    conversation so far, without images."""
    state["doing"] = "looking and thinking" if state["camera"] else "thinking"
    frame = eyes.look() if state["camera"] else None
    if state["camera"] and frame is None:
        print("The camera is on but gave no picture; answering without looking.", flush=True)
    reply = llm.think(history, text, frame)
    if "see" in reply:
        print(f"Reachy sees: {reply['see']}", flush=True)
    note(who="reachy", text=reply["say"], moves=reply["moves"])
    state["doing"] = "talking"
    # The voice reads letters and punctuation; emoji only show on the page.
    spoken = "".join(c for c in reply["say"] if c.isascii() or c.isalpha())
    seconds = mouth.say(llm.speak(spoken), state["volume"] / 100) if mouth else 2.0
    body.act(reply["moves"], seconds)
    if mouth:
        mouth.wait()
    # Keep the last six exchanges, so the brain remembers the conversation.
    return (history + [{"role": "user", "content": text},
                       {"role": "assistant", "content": reply["say"]}])[-12:]


app = FastAPI(title="Reachy Mini")


class Message(BaseModel):
    text: str


class Switch(BaseModel):
    on: bool


class Volume(BaseModel):
    volume: int = Field(ge=0, le=100)


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return PAGE


@app.get("/events")
def events(after: int = -1) -> dict:
    return {"events": log[after + 1:], **state}


@app.post("/say")
def say(message: Message) -> None:
    inbox.put(message.text)


@app.post("/camera")
def switch_camera(switch: Switch) -> None:
    if state["camera"] is not None:
        state["camera"] = switch.on


@app.post("/microphone")
def switch_microphone(switch: Switch) -> None:
    if state["microphone"] is not None:
        state["microphone"] = switch.on
        if switch.on:
            microphone.set()
        else:
            microphone.clear()


@app.post("/volume")
def set_volume(volume: Volume) -> None:
    """Takes effect from Reachy's next answer on."""
    if state["volume"] is not None:
        state["volume"] = volume.volume


PAGE = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Reachy Mini</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 44rem; padding: 0 1rem; }
    header { display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
    .switches { display: flex; gap: .5rem; }
    .switch { border: 2px solid; border-radius: 2rem; font-weight: 600; }
    .switch.on { background: #e6f4ea; border-color: #2f855a; color: #22543d; }
    .switch.off { background: #fdecec; border-color: #c53030; color: #9b2c2c; }
    .switch:disabled { background: #f1f1f4; border-color: #ccc; color: #888; cursor: default; }
    .volume { display: flex; align-items: center; gap: .4rem; font-weight: 600; white-space: nowrap; }
    .volume output { min-width: 2.5rem; }
    #doing { color: #888; }
    #log { display: flex; flex-direction: column; gap: .6rem; margin: 1.5rem 0; }
    .you, .reachy { padding: .6rem .9rem; border-radius: 1rem; max-width: 80%; }
    .you { align-self: flex-end; background: #2b6cb0; color: white; }
    .reachy { align-self: flex-start; background: #f1f1f4; }
    .moves { color: #888; font-size: .85rem; }
    form { display: flex; gap: .5rem; }
    input { flex: 1; padding: .6rem; font: inherit; }
    button { padding: .6rem 1rem; font: inherit; cursor: pointer; }
  </style>
</head>
<body>
  <header>
    <h1>🤖 Reachy Mini</h1>
    <div class="switches">
      <button class="switch" id="camera" data-name="Camera" data-icon="📷"></button>
      <button class="switch" id="microphone" data-name="Microphone" data-icon="🎤"></button>
      <label class="volume" title="How loud Reachy talks">
        <span id="speaker">🔊</span>
        <input type="range" id="volume" min="0" max="100" step="5">
        <output id="level"></output>
      </label>
    </div>
  </header>
  <p id="doing">connecting…</p>
  <div id="log"></div>
  <form id="form"><input id="text" placeholder="Talk to Reachy, or type here" autocomplete="off"><button>Send</button></form>
  <script>
    let last = -1;
    const log = document.getElementById("log");
    const switches = [document.getElementById("camera"), document.getElementById("microphone")];
    // Each switch says plainly whether it is on, off, or not there, and clicking it flips it.
    function show(button, on, ready) {
      button.dataset.on = on;
      button.disabled = on === null;
      button.className = "switch " + (on === null ? "" : on ? "on" : "off");
      const name = button.dataset.name;
      button.textContent = `${button.dataset.icon} ${name} ${!ready ? "…" : on === null ? "not found" : on ? "on" : "off"}`;
      button.title = on === null ? `Reachy has no ${name.toLowerCase()}` : `Click to turn the ${name.toLowerCase()} ${on ? "off" : "on"}`;
    }
    for (const button of switches) {
      button.onclick = () => {
        const on = button.dataset.on !== "true";
        show(button, on, true);
        fetch(`/${button.id}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({on})});
      };
    }
    const volume = document.getElementById("volume");
    function showVolume(level, ready) {
      volume.disabled = level === null;
      if (level !== null) volume.value = level;
      document.getElementById("level").textContent = !ready ? "…" : level === null ? "no speaker" : `${volume.value}%`;
      document.getElementById("speaker").textContent = level === null || volume.value == 0 ? "🔇" : "🔊";
    }
    volume.oninput = () => showVolume(Number(volume.value), true);
    volume.onchange = () => fetch("/volume", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({volume: Number(volume.value)})});
    document.getElementById("form").onsubmit = event => {
      event.preventDefault();
      const input = document.getElementById("text");
      if (input.value.trim()) fetch("/say", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text: input.value})});
      input.value = "";
    };
    async function poll() {
      try {
        const reply = await (await fetch(`/events?after=${last}`)).json();
        document.getElementById("doing").textContent = `Reachy is ${reply.doing}…`;
        for (const button of switches) show(button, reply[button.id], reply.ready);
        if (document.activeElement !== volume) showVolume(reply.volume, reply.ready);  // Don't jump while it is being dragged.
        for (const event of reply.events) {
          const bubble = document.createElement("div");
          bubble.className = event.who;
          bubble.append(event.text);
          if (event.moves?.length) bubble.insertAdjacentHTML("beforeend", `<div class="moves">${event.moves.join(" · ")}</div>`);
          log.append(bubble);
          last = event.id;
        }
      } catch {
        document.getElementById("doing").textContent = "disconnected";
      }
      setTimeout(poll, 500);
    }
    poll();
  </script>
</body>
</html>
"""


def wake_up(parts: dict) -> None:
    """Starts the daemon, the models and the robot, which takes from seconds to minutes, then starts
    listening and talking. Puts what it started in `parts`, for main to stop. When something fails
    to start, it stops the app."""
    try:
        parts["daemon"] = robot.start_daemon(sim=SIM)
        card = None if SIM else senses.sound_card()
        downloading = "-hf" in llm.BRAIN[1]
        state["doing"] = "loading its models" + (" (the first run downloads its brain, about 22 GB)" if downloading else "")
        print(f"Reachy's brain is {llm.BRAIN[0]}" + (", downloaded on the first run." if downloading else "."), flush=True)
        # Without a sound card Reachy can neither hear nor speak, so it only needs its brain.
        parts["servers"] = llm.start_servers(llm.BRAIN) if card is None else llm.start_servers(llm.EARS, llm.BRAIN, llm.MOUTH)
        state["doing"] = "waking up"
        parts["body"] = body = robot.Robot()
    except Exception as error:
        print(f"Reachy could not start: {error}", flush=True)
        state["doing"] = f"not starting: {error}"
        os.kill(os.getpid(), signal.SIGTERM)  # Stops the page, and main stops what did start.
        return
    eyes = senses.Eyes()
    state["camera"] = True if eyes.camera is not None else None
    if card is None:
        print("No Reachy Mini sound card: type to Reachy on the page instead.", flush=True)
    else:
        state["microphone"] = True
        microphone.set()
        threading.Thread(target=listen, args=(senses.Ears(card, busy, microphone),), daemon=True).start()
    mouth = senses.Mouth(card) if card is not None else None
    if mouth:
        state["volume"] = 50
    state["ready"] = True
    threading.Thread(target=converse, args=(body, mouth, eyes), daemon=True).start()
    print("Reachy is ready.", flush=True)


def main() -> None:
    # The page comes up first, so the address `celeste run` prints works right away; it says
    # "starting up" until Reachy is ready.
    parts: dict = {}
    threading.Thread(target=wake_up, args=(parts,), daemon=True).start()
    print("The page is on port 8080; Reachy is starting up.", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=8080, log_level="warning")
    finally:
        if "body" in parts:
            parts["body"].close()
        for process in [*parts.get("servers", []), parts.get("daemon")]:
            if process:
                process.terminate()
        if "daemon" in parts:
            parts["daemon"].wait()


if __name__ == "__main__":
    main()
