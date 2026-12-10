// The benchmark page: crawls the site from "/", loads every page and asset it
// finds, then downloads the files in /files/index.json, and reports times and
// rates. Every request skips the browser cache.

const CONCURRENCY = 6;

interface Timing {
  bytes: number;
  firstByte: number;
}

interface Download {
  path: string;
  size: number;
  sha256: string;
}

const button = document.querySelector<HTMLButtonElement>("button.run")!;
const log = document.querySelector<HTMLElement>(".log")!;
const pageRows = document.querySelector("[data-pages] tbody")!;
const downloadRows = document.querySelector("[data-downloads] tbody")!;
let runs = 0;

const milliseconds = (value: number) => `${value.toFixed(0)} ms`;
const rate = (bytes: number, ms: number) => `${((bytes * 8) / (ms / 1000) / 1e6).toFixed(1)} Mbit/s`;
const size = (bytes: number) => (bytes >= 2 ** 20 ? `${(bytes / 2 ** 20).toFixed(1)} MB` : `${(bytes / 1024).toFixed(0)} KB`);

function percentile(values: number[], fraction: number) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * fraction))] ?? 0;
}

function row(target: Element, cells: string[], numeric: number[]) {
  const tr = document.createElement("tr");
  cells.forEach((text, index) => {
    const td = document.createElement("td");
    td.textContent = text;
    if (numeric.includes(index)) td.className = "number";
    tr.append(td);
  });
  target.append(tr);
}

/** Fetches a URL and reads its whole body, timing the first byte. */
async function load(url: string): Promise<Timing & { body: ArrayBuffer }> {
  const start = performance.now();
  const response = await fetch(url, { cache: "no-store" });
  const firstByte = performance.now() - start;
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  const body = await response.arrayBuffer();
  return { body, bytes: body.byteLength, firstByte };
}

/** The same-origin pages and assets a page references. */
function references(html: string, base: string): { pages: string[]; assets: string[] } {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const urls = (selector: string, attribute: string) =>
    [...doc.querySelectorAll(selector)].flatMap((element) => {
      const value = element.getAttribute(attribute) ?? "";
      const parts = attribute === "srcset" ? value.split(",").map((entry) => entry.trim().split(/\s+/)[0]) : [value];
      return parts
        .filter(Boolean)
        .map((part) => new URL(part, base))
        .filter((url) => url.origin === location.origin)
        .map((url) => url.pathname);
    });
  return {
    pages: urls("a[href]:not([download])", "href"),
    assets: [
      ...urls("link[rel=stylesheet], link[rel=icon]", "href"),
      ...urls("script[src]", "src"),
      ...urls("img[src]", "src"),
      ...urls("img[srcset], source[srcset]", "srcset"),
    ],
  };
}

/** Runs `task` over `items`, at most CONCURRENCY at a time. */
async function pool<T, R>(items: T[], task: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = [];
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const index = next++;
      results[index] = await task(items[index]);
    }
  }
  await Promise.all(Array.from({ length: CONCURRENCY }, worker));
  return results;
}

/** The paths not in `seen`, each once, which it then adds to `seen`. */
function unseen(seen: Set<string>, paths: string[]): string[] {
  const fresh = [...new Set(paths)].filter((path) => !seen.has(path));
  fresh.forEach((path) => seen.add(path));
  return fresh;
}

async function pagesAndAssets() {
  const start = performance.now();
  const timings: Timing[] = [];
  const seenPages = new Set(["/"]);
  const seenAssets = new Set<string>();
  let wave = ["/"];
  while (wave.length > 0) {
    log.textContent = `Loading ${wave.length} pages…`;
    const loaded = await pool(wave, async (path) => {
      const result = await load(path);
      timings.push(result);
      return references(new TextDecoder().decode(result.body), new URL(path, location.origin).href);
    });
    const assets = unseen(seenAssets, loaded.flatMap((found) => found.assets));
    log.textContent = `Loading ${assets.length} assets…`;
    timings.push(...(await pool(assets, load)));
    wave = unseen(seenPages, loaded.flatMap((found) => found.pages).filter((path) => !path.startsWith("/files/")));
  }
  const total = performance.now() - start;
  const bytes = timings.reduce((sum, timing) => sum + timing.bytes, 0);
  const firstBytes = timings.map((timing) => timing.firstByte);
  row(
    pageRows,
    [
      String(runs),
      String(timings.length),
      size(bytes),
      milliseconds(total),
      milliseconds(percentile(firstBytes, 0.5)),
      milliseconds(percentile(firstBytes, 0.95)),
      rate(bytes, total),
    ],
    [1, 2, 3, 4, 5, 6],
  );
}

async function downloads() {
  const { body } = await load("/files/index.json");
  const files: Download[] = JSON.parse(new TextDecoder().decode(body));
  for (const file of files) {
    log.textContent = `Downloading ${file.path}…`;
    const start = performance.now();
    const result = await load(file.path);
    const total = performance.now() - start;
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", result.body)))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
    row(
      downloadRows,
      [
        `${file.path} (run ${runs})`,
        milliseconds(result.firstByte),
        milliseconds(total),
        rate(result.bytes, total),
        digest === file.sha256 ? "matches" : "DIFFERS",
      ],
      [1, 2, 3],
    );
  }
}

button.addEventListener("click", async () => {
  button.disabled = true;
  runs += 1;
  try {
    await pagesAndAssets();
    await downloads();
    log.textContent = `Run ${runs} finished.`;
  } catch (error) {
    log.textContent = `Run ${runs} failed: ${error}`;
  } finally {
    button.disabled = false;
  }
});
