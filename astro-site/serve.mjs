// Serves the built Astro site in dist/ on 127.0.0.1:4321, the port pixi.toml
// declares as `site`.
//
// It uses Node's standard library only, so the device needs nothing but
// nodejs. Responses are sent as they are on disk, uncompressed, with
// `Cache-Control: no-store`, so every page load moves every byte through the
// port forward and repeated loads are comparable. Connections are kept alive,
// as a browser expects from HTTP/1.1.

import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, normalize, resolve, sep } from "node:path";

const HOST = process.env.HOST ?? "127.0.0.1";
const PORT = Number(process.env.PORT ?? 4321);
const ROOT = resolve(import.meta.dirname, "dist");

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
  ".avif": "image/avif",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml",
  ".woff2": "font/woff2",
};

// The file a request path names: a file in dist/, or the index.html of a
// directory. Paths outside dist/ name nothing.
async function fileFor(pathname) {
  let path;
  try {
    path = normalize(join(ROOT, decodeURIComponent(pathname)));
  } catch {
    return null;
  }
  if (path !== ROOT && !path.startsWith(ROOT + sep)) return null;
  for (const candidate of [path, join(path, "index.html")]) {
    const info = await stat(candidate).catch(() => null);
    if (info?.isFile()) return { path: candidate, size: info.size };
  }
  return null;
}

const server = createServer(async (request, response) => {
  const { pathname } = new URL(request.url, "http://site");
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.writeHead(405, { allow: "GET, HEAD" }).end();
    return;
  }
  const file = await fileFor(pathname);
  if (!file) {
    const missing = await fileFor("/404.html");
    response.writeHead(404, { "content-type": TYPES[".html"], "cache-control": "no-store" });
    if (missing && request.method === "GET") createReadStream(missing.path).pipe(response);
    else response.end();
    return;
  }
  response.writeHead(200, {
    "content-type": TYPES[extname(file.path)] ?? "application/octet-stream",
    "content-length": file.size,
    "cache-control": "no-store",
  });
  if (request.method === "HEAD") {
    response.end();
    return;
  }
  createReadStream(file.path)
    .on("error", () => response.destroy())
    .pipe(response);
});

server.keepAliveTimeout = 60_000;
server.listen(PORT, HOST, () => {
  console.log(`serving ${ROOT} at http://${HOST}:${PORT}`);
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    server.close();
    server.closeAllConnections();
  });
}
