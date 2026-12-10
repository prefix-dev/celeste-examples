// Measures a running copy of the site: `node scripts/measure.mjs [URL] [--runs N]`.
//
// Each run requests every file of the local dist/ build from URL, six at a
// time as a browser does, then downloads the files in /files/index.json one
// after another and checks their SHA-256 digests. It prints, per run, the
// request count, bytes, total time, first-byte latency and throughput.
// Point it at the address `celeste run` or `celeste apps port-forward`
// prints, then at `pixi run start` on this computer for a baseline.

import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { parseArgs } from "node:util";

const CONCURRENCY = 6;
const DIST = join(import.meta.dirname, "..", "dist");

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { runs: { type: "string", default: "3" } },
});
const base = new URL(positionals[0] ?? "http://127.0.0.1:4321");
const runs = Number(values.runs);

/** Every file of dist/ as a URL path, without the large downloads. */
function sitePaths() {
  return readdirSync(DIST, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => "/" + relative(DIST, join(entry.parentPath, entry.name)).split(sep).join("/"))
    .filter((path) => !path.endsWith(".bin"))
    .map((path) => path.replace(/(^|\/)index\.html$/, "$1"));
}

/** Requests a path and reads its whole body, timing the first byte. */
async function load(path) {
  const start = performance.now();
  const response = await fetch(new URL(path, base), { headers: { "cache-control": "no-cache" } });
  const firstByte = performance.now() - start;
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  const body = Buffer.from(await response.arrayBuffer());
  return { body, firstByte, total: performance.now() - start };
}

async function pool(items, task) {
  const results = [];
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const index = next++;
      results[index] = await task(items[index]);
    }
  };
  await Promise.all(Array.from({ length: CONCURRENCY }, worker));
  return results;
}

const percentile = (values, fraction) => {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * fraction))];
};
const ms = (value) => `${value.toFixed(0)} ms`.padStart(9);
const mbit = (bytes, milliseconds) => `${((bytes * 8) / (milliseconds / 1000) / 1e6).toFixed(1)} Mbit/s`.padStart(14);
const mb = (bytes) => `${(bytes / 2 ** 20).toFixed(1)} MB`.padStart(9);

const paths = sitePaths();
const downloads = JSON.parse(readFileSync(join(DIST, "files", "index.json"), "utf8"));
console.log(`${base.origin}: ${paths.length} site files, ${downloads.length} downloads, ${runs} runs\n`);

for (let run = 1; run <= runs; run++) {
  const start = performance.now();
  const results = await pool(paths, load);
  const total = performance.now() - start;
  const bytes = results.reduce((sum, result) => sum + result.body.length, 0);
  const firstBytes = results.map((result) => result.firstByte);
  console.log(
    `run ${run}  site       ${String(results.length).padStart(3)} requests ${mb(bytes)} ${ms(total)}` +
      `  first byte median ${ms(percentile(firstBytes, 0.5))} p95 ${ms(percentile(firstBytes, 0.95))}${mbit(bytes, total)}`,
  );
  for (const download of downloads) {
    const result = await load(download.path);
    const digest = createHash("sha256").update(result.body).digest("hex");
    if (digest !== download.sha256) throw new Error(`${download.path}: digest differs, the bytes arrived damaged`);
    console.log(
      `run ${run}  ${download.path.padEnd(15)}           ${mb(result.body.length)} ${ms(result.total)}` +
        `  first byte        ${ms(result.firstByte)}                ${mbit(result.body.length, result.total)}`,
    );
  }
}
