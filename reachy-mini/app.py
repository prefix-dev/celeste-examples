"""Talk to Reachy Mini.

Reachy listens all the time through its microphone, answers out loud through its speaker, and moves
while it talks. With its eyes open it looks through its camera before it answers. A page on
127.0.0.1:8080 shows the conversation, switches the eyes on and off, and takes typed messages too.

`python app.py --sim` runs a MuJoCo simulation of the robot instead, for a computer without one;
there you type to Reachy and read its answers.
"""

import base64
import queue
import sys
import threading
import time

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import llm
import robot
import senses

SIM = "--sim" in sys.argv

inbox: queue.Queue[str] = queue.Queue()  # What people said or typed, in order.
busy = threading.Event()  # Set while Reachy thinks and talks, so it does not hear itself.
log: list[dict] = []  # The conversation, as the page shows it.
state = {"eyes": True, "doing": "starting up"}


def note(**event) -> None:
    log.append({"id": len(log), **event})


def listen(ears: senses.Ears) -> None:
    while True:
        wav = ears.utterance()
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
        text = inbox.get()
        busy.set()
        note(who="you", text=text)
        try:
            history = answer(body, mouth, eyes, history, text)
        except Exception as error:
            note(who="reachy", text=f"Oops, something went wrong: {error}", moves=["sad"], saw=None)
        time.sleep(0.3)  # Let the room go quiet before listening again.
        busy.clear()


def answer(body: robot.Robot, mouth: senses.Mouth | None, eyes: senses.Eyes, history: list, text: str) -> list:
    """Looks (with its eyes open), thinks, and answers out loud while moving. Returns the
    conversation so far, without images."""
    state["doing"] = "looking and thinking" if state["eyes"] else "thinking"
    frame = eyes.look() if state["eyes"] else None
    reply = llm.think(history, text, frame)
    note(who="reachy", text=reply["say"], moves=reply["moves"],
         saw=base64.b64encode(frame).decode() if frame else None)
    state["doing"] = "talking"
    # The voice reads letters and punctuation; emoji only show on the page.
    spoken = "".join(c for c in reply["say"] if c.isascii() or c.isalpha())
    seconds = mouth.say(llm.speak(spoken)) if mouth else 2.0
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
    open: bool


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return PAGE


@app.get("/events")
def events(after: int = -1) -> dict:
    return {"events": log[after + 1:], **state}


@app.post("/say")
def say(message: Message) -> None:
    inbox.put(message.text)


@app.post("/eyes")
def switch_eyes(switch: Switch) -> None:
    state["eyes"] = switch.open


PAGE = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Reachy Mini</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 44rem; padding: 0 1rem; }
    header { display: flex; align-items: center; justify-content: space-between; }
    #doing { color: #888; }
    #log { display: flex; flex-direction: column; gap: .6rem; margin: 1.5rem 0; }
    .you, .reachy { padding: .6rem .9rem; border-radius: 1rem; max-width: 80%; }
    .you { align-self: flex-end; background: #2b6cb0; color: white; }
    .reachy { align-self: flex-start; background: #f1f1f4; }
    .reachy img { display: block; max-width: 16rem; border-radius: .5rem; margin-bottom: .4rem; }
    .moves { color: #888; font-size: .85rem; }
    form { display: flex; gap: .5rem; }
    input { flex: 1; padding: .6rem; font: inherit; }
    button { padding: .6rem 1rem; font: inherit; cursor: pointer; }
  </style>
</head>
<body>
  <header>
    <h1>🤖 Reachy Mini</h1>
    <button id="eyes"></button>
  </header>
  <p id="doing">connecting…</p>
  <div id="log"></div>
  <form id="form"><input id="text" placeholder="Talk to Reachy, or type here" autocomplete="off"><button>Send</button></form>
  <script>
    let last = -1, eyes = true;
    const log = document.getElementById("log"), button = document.getElementById("eyes");
    const show = () => button.textContent = eyes ? "👀 Eyes open" : "😌 Eyes closed";
    button.onclick = () => {
      eyes = !eyes; show();
      fetch("/eyes", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({open: eyes})});
    };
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
        eyes = reply.eyes; show();
        for (const event of reply.events) {
          const bubble = document.createElement("div");
          bubble.className = event.who;
          if (event.saw) bubble.insertAdjacentHTML("beforeend", `<img src="data:image/jpeg;base64,${event.saw}">`);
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


def main() -> None:
    daemon = robot.start_daemon(sim=SIM)
    card = None if SIM else senses.sound_card()
    # Without a sound card Reachy can neither hear nor speak, so it only needs its brain.
    servers = llm.start_servers(llm.BRAIN) if card is None else llm.start_servers(llm.EARS, llm.BRAIN, llm.MOUTH)
    body = robot.Robot()
    eyes = senses.Eyes()
    state["eyes"] = eyes.camera is not None
    if card is None:
        print("No Reachy Mini sound card: type to Reachy on the page instead.", flush=True)
    else:
        threading.Thread(target=listen, args=(senses.Ears(card, busy),), daemon=True).start()
    mouth = senses.Mouth(card) if card is not None else None
    threading.Thread(target=converse, args=(body, mouth, eyes), daemon=True).start()
    print("Reachy is ready: open the page on port 8080.", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=8080, log_level="warning")
    finally:
        body.close()
        for process in [*servers, daemon]:
            process.terminate()
        daemon.wait()


if __name__ == "__main__":
    main()
