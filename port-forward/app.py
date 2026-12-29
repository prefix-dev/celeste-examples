"""A small robot dashboard: a page, a JSON status endpoint and a WebSocket
that streams a live reading, all on 127.0.0.1:8080.

It listens on loopback only. On a device, the only way to reach it is
`celeste run start` or `celeste workspace port-forward start dashboard`,
which carry connections to the port the manifest declares as `dashboard`.
"""

import asyncio
import math
import os
import platform
import socket
import time

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

app = FastAPI(title="Celeste port-forward demo")
STARTED = time.monotonic()

PAGE = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Celeste demo dashboard</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 3rem auto; max-width: 40rem; }
    .reading { font-size: 4rem; font-variant-numeric: tabular-nums; }
    dt { font-weight: 600; }
    #state { color: #888; }
  </style>
</head>
<body>
  <h1>Dashboard on <span id="host"></span></h1>
  <p class="reading" id="reading">&ndash;</p>
  <p id="state">connecting&hellip;</p>
  <dl id="status"></dl>
  <script>
    fetch("/status").then(r => r.json()).then(status => {
      document.getElementById("host").textContent = status.host;
      const list = document.getElementById("status");
      for (const [key, value] of Object.entries(status)) {
        list.insertAdjacentHTML("beforeend", `<dt>${key}</dt><dd>${value}</dd>`);
      }
    });
    const socket = new WebSocket(`ws://${location.host}/live`);
    socket.onopen = () => document.getElementById("state").textContent = "live over WebSocket";
    socket.onclose = () => document.getElementById("state").textContent = "disconnected";
    socket.onmessage = event => {
      document.getElementById("reading").textContent = JSON.parse(event.data).value.toFixed(3);
    };
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def page() -> str:
    return PAGE


@app.get("/status")
async def status() -> dict:
    return {
        "host": socket.gethostname(),
        "platform": f"{platform.system()} {platform.machine()}",
        "python": platform.python_version(),
        "pid": os.getpid(),
        "uptime_seconds": round(time.monotonic() - STARTED, 1),
    }


@app.websocket("/live")
async def live(websocket: WebSocket) -> None:
    """Sends a slowly changing reading ten times a second."""
    await websocket.accept()
    try:
        while True:
            elapsed = time.monotonic() - STARTED
            await websocket.send_json({"value": math.sin(elapsed / 2)})
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    print("dashboard on http://127.0.0.1:8080", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8080, log_level="info")
