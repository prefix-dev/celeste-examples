"""Shows the RDP desktop in a browser with IronRDP, Devolutions' RDP client
compiled to WebAssembly.

Serves a page at `/` that loads IronRDP from the jsDelivr CDN, and a WebSocket
at `/rdp` that carries the session to the RDP server. Browsers cannot open
TCP connections or do RDP's TLS upgrade themselves, so the WebSocket speaks
IronRDP's RDCleanPath extension: the first message asks for the connection,
this proxy sends the X.224 request, upgrades to TLS and answers with the
server's certificates, and from then on it relays bytes both ways.

Every session goes to the RDP server given on the command line, whatever
destination the browser names, so the page reaches nothing else. The page
carries the RDP account's password, which `DESKTOP_RDP_PASSWORD` gives: only
serve it on loopback, behind a forward that checks who connects.
"""

import argparse
import asyncio
import json
import os
import ssl
import sys

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

# The versions the page loads, with the hashes jsDelivr's copies must match.
IRON_REMOTE_DESKTOP = (
    "https://cdn.jsdelivr.net/npm/@devolutions/iron-remote-desktop@0.12.1/"
    "iron-remote-desktop.js",
    "sha384-nJo3nxtnEpgCCtQlcA5CGYtYN8UjRq+dKZcuPqwvkRcoXCT4ywy31ODbCw90YJPq",
)
IRON_REMOTE_DESKTOP_RDP = (
    "https://cdn.jsdelivr.net/npm/@devolutions/iron-remote-desktop-rdp@0.9.0/"
    "iron-remote-desktop-rdp.js",
    "sha384-J9+kjtBbWnaWbGIoVNf/AAt6PkG+DwZQ45gcdUKunEIQ5a1pb6upnbHkuIaOaVKV",
)

PAGE = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Desktop</title>
<style>
  html, body { margin: 0; height: 100%; background: #111; color: #ddd; font: 14px sans-serif; }
  iron-remote-desktop { display: block; width: 100vw; height: 100vh; }
  #status { position: fixed; inset: auto 0 0 0; padding: 6px 10px; background: #000c; }
  #status:empty { display: none; }
</style>
<script type="importmap">IMPORT_MAP</script>
<div id="status">Connecting…</div>
<script type="module">
import "iron-remote-desktop";
import { Backend, init, enableCredssp, credentialsCallback } from "iron-remote-desktop-rdp";

const account = JSON.parse(document.getElementById("account").textContent);
const status = document.getElementById("status");
const show = (text) => { status.textContent = text; };

await init(new URLSearchParams(location.search).get("log") ?? "WARN");
const desktop = document.createElement("iron-remote-desktop");
desktop.module = Backend;
desktop.setAttribute("scale", "fit");
desktop.setAttribute("flexcenter", "true");
desktop.setAttribute("verbose", String(new URLSearchParams(location.search).has("log")));
desktop.addEventListener("ready", async (event) => {
  const ui = event.detail.irgUserInteraction;
  // Weston ignores Unicode key events, so every key goes as a scancode.
  ui.setKeyboardUnicodeMode(false);
  const proxy = new URL("rdp", location.href);
  proxy.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const config = ui.configBuilder()
    .withUsername(account.username)
    .withPassword(account.password)
    .withDestination("desktop")
    .withProxyAddress(proxy.href)
    .withAuthToken("none")
    .withDesktopSize({ width: innerWidth & ~1, height: innerHeight & ~1 })
    .withExtension(enableCredssp(true))
    .withExtension(credentialsCallback(() => account))
    .build();
  try {
    const session = await ui.connect(config);
    ui.setVisibility(true);
    show("");
    const ended = await session.run();
    show(`Disconnected: ${ended.reason()}. Reload to connect again.`);
  } catch (error) {
    show(`Not connected: ${error?.backtrace?.() ?? error}. Reload to try again.`);
  }
});
document.body.append(desktop);
</script>
<script type="application/json" id="account">ACCOUNT</script>
"""

# RDCleanPath messages are DER: a SEQUENCE of context-tagged fields.
VERSION = 3390
SEQUENCE, INTEGER, OCTET_STRING, UTF8_STRING = 0x30, 0x02, 0x04, 0x0C


def der(tag: int, content: bytes) -> bytes:
    length = len(content)
    if length < 0x80:
        return bytes([tag, length]) + content
    size = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(size)]) + size + content


def der_integer(value: int) -> bytes:
    return der(INTEGER, value.to_bytes(value.bit_length() // 8 + 1, "big", signed=True))


def field(number: int, content: bytes) -> bytes:
    return der(0xA0 + number, content)


def der_items(data: bytes) -> list[tuple[int, bytes]]:
    """The tag and content of each element in `data`."""
    items, offset = [], 0
    while offset < len(data):
        tag, length = data[offset], data[offset + 1]
        offset += 2
        if length & 0x80:
            size = length & 0x7F
            length = int.from_bytes(data[offset:offset + size], "big")
            offset += size
        items.append((tag, data[offset:offset + length]))
        offset += length
    return items


def parse_request(message: bytes) -> bytes:
    """The X.224 Connection Request an RDCleanPath request carries."""
    [(tag, body)] = der_items(message)
    if tag != SEQUENCE:
        raise ValueError("not an RDCleanPath request")
    fields = {tag & 0x1F: der_items(content)[0][1] for tag, content in der_items(body)}
    if int.from_bytes(fields.get(0, b""), "big") != VERSION or 6 not in fields:
        raise ValueError("unsupported RDCleanPath request")
    return fields[6]


def response(x224: bytes, certificates: list[bytes], server: str) -> bytes:
    chain = der(SEQUENCE, b"".join(der(OCTET_STRING, cert) for cert in certificates))
    return der(SEQUENCE, field(0, der_integer(VERSION)) + field(6, der(OCTET_STRING, x224))
               + field(7, chain) + field(9, der(UTF8_STRING, server.encode())))


def error_response(http_status: int) -> bytes:
    failure = der(SEQUENCE, field(0, der_integer(1)) + field(1, der_integer(http_status)))
    return der(SEQUENCE, field(0, der_integer(VERSION)) + field(1, failure))


async def connect_rdp(host: str, port: int, x224_request: bytes):
    """Opens the RDP connection up to TLS, as the browser cannot."""
    reader, writer = await asyncio.open_connection(host, port)
    writer.write(x224_request)
    header = await reader.readexactly(4)  # TPKT: version, reserved, length
    x224_confirm = header + await reader.readexactly(int.from_bytes(header[2:], "big") - 4)
    # The client checks the certificate itself, from the chain sent back.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    await writer.start_tls(context)
    certificates = writer.get_extra_info("ssl_object").get_unverified_chain()
    return reader, writer, x224_confirm, [bytes(cert) for cert in certificates]


async def relay(websocket: ServerConnection, host: str, port: int) -> None:
    try:
        x224_request = parse_request(await websocket.recv())
        reader, writer, x224_confirm, certificates = await connect_rdp(host, port, x224_request)
    except (OSError, ValueError, asyncio.IncompleteReadError) as error:
        print(f"rdp_web: {error}", file=sys.stderr, flush=True)
        await websocket.send(error_response(502))
        return
    await websocket.send(response(x224_confirm, certificates, f"{host}:{port}"))

    async def to_server():
        async for message in websocket:
            writer.write(message)
            await writer.drain()

    async def to_browser():
        while data := await reader.read(1 << 16):
            await websocket.send(data)

    tasks = [asyncio.create_task(to_server()), asyncio.create_task(to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        writer.close()


def page(account: dict[str, str]) -> bytes:
    import_map = {
        "imports": {"iron-remote-desktop": IRON_REMOTE_DESKTOP[0],
                    "iron-remote-desktop-rdp": IRON_REMOTE_DESKTOP_RDP[0]},
        "integrity": dict([IRON_REMOTE_DESKTOP, IRON_REMOTE_DESKTOP_RDP]),
    }
    # `</` cannot end the script blocks early once escaped.
    as_script = lambda value: json.dumps(value).replace("</", "<\\/")
    return (PAGE.replace("IMPORT_MAP", as_script(import_map))
            .replace("ACCOUNT", as_script(account))).encode()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--listen", default="127.0.0.1:6080", help="HOST:PORT to serve on")
    parser.add_argument("--rdp", default="127.0.0.1:3389", help="HOST:PORT of the RDP server")
    parser.add_argument("--username", default="desktop", help="the RDP account")
    arguments = parser.parse_args()
    listen_host, listen_port = arguments.listen.rsplit(":", 1)
    rdp_host, rdp_port = arguments.rdp.rsplit(":", 1)
    body = page({"username": arguments.username,
                 "password": os.environ["DESKTOP_RDP_PASSWORD"]})

    def serve_page(connection: ServerConnection, request: Request) -> Response | None:
        if request.path.split("?")[0].endswith("/rdp"):
            return None  # The WebSocket handshake goes on.
        headers = Headers({"Content-Type": "text/html; charset=utf-8",
                           "Cache-Control": "no-store",
                           "Content-Length": str(len(body))})
        return Response(200, "OK", headers, body)

    async with serve(lambda websocket: relay(websocket, rdp_host, int(rdp_port)),
                     listen_host, int(listen_port), process_request=serve_page,
                     max_size=None, compression=None) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
