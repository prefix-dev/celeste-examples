// Generates the files the site serves that are too large to keep in git:
//
// - src/assets/gallery/*.png: photo-sized images that Astro turns into
//   responsive WebP variants during the build.
// - public/files/*.bin: incompressible downloads of fixed sizes, with their
//   sizes and SHA-256 digests in public/files/index.json, for throughput
//   tests.
//
// Every byte comes from a fixed seed, so each run writes the same files and
// measurements from different computers load the same site. Existing files
// are kept.

import { createHash } from "node:crypto";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { deflateSync } from "node:zlib";

const ROOT = join(import.meta.dirname, "..");
const GALLERY = join(ROOT, "src", "assets", "gallery");
const FILES = join(ROOT, "public", "files");

const IMAGES = 12;
const IMAGE_WIDTH = 1600;
const IMAGE_HEIGHT = 1067;
const DOWNLOADS = [
  { name: "1mb.bin", size: 1 << 20 },
  { name: "10mb.bin", size: 10 << 20 },
  { name: "50mb.bin", size: 50 << 20 },
];

/** A xorshift32 generator: fast, seeded and good enough to defeat compression. */
function random(seed) {
  let state = seed >>> 0 || 1;
  return () => {
    state ^= state << 13;
    state >>>= 0;
    state ^= state >>> 17;
    state ^= state << 5;
    state >>>= 0;
    return state;
  };
}

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(bytes) {
  let c = 0xffffffff;
  for (const byte of bytes) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const head = Buffer.alloc(8);
  head.writeUInt32BE(data.length, 0);
  head.write(type, 4, "ascii");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), data])), 0);
  return Buffer.concat([head, data, crc]);
}

/** An 8-bit RGB PNG of `pixel(x, y)`, which returns [r, g, b]. */
function png(width, height, pixel) {
  const rows = Buffer.alloc((width * 3 + 1) * height);
  let offset = 0;
  for (let y = 0; y < height; y++) {
    rows[offset++] = 0;
    for (let x = 0; x < width; x++) {
      const [r, g, b] = pixel(x, y);
      rows[offset++] = r;
      rows[offset++] = g;
      rows[offset++] = b;
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8;
  header[9] = 2;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows, { level: 6 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

const clamp = (value) => Math.max(0, Math.min(255, Math.round(value)));

/** Fractal value noise in [0, 1): `octaves` layers of smoothed lattice noise. */
function noise(seed, octaves) {
  const lattice = (x, y) => {
    let h = (Math.imul(x, 374761393) + Math.imul(y, 668265263) + Math.imul(seed, 2246822519)) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 2 ** 32;
  };
  const smooth = (t) => t * t * (3 - 2 * t);
  const layer = (x, y) => {
    const x0 = Math.floor(x);
    const y0 = Math.floor(y);
    const sx = smooth(x - x0);
    const sy = smooth(y - y0);
    const top = lattice(x0, y0) + (lattice(x0 + 1, y0) - lattice(x0, y0)) * sx;
    const bottom = lattice(x0, y0 + 1) + (lattice(x0 + 1, y0 + 1) - lattice(x0, y0 + 1)) * sx;
    return top + (bottom - top) * sy;
  };
  return (x, y) => {
    let sum = 0;
    let weight = 0.5;
    let scale = 1;
    for (let octave = 0; octave < octaves; octave++) {
      sum += layer(x * scale, y * scale) * weight;
      weight /= 2;
      scale *= 2;
    }
    return sum;
  };
}

/**
 * A landscape: a sky with clouds, a sun, three ridges of textured rock and
 * film grain. The texture gives every downscaled size detail to encode, so
 * the WebP files weigh about what photos of their size do.
 */
function landscape(index) {
  const next = random(0x5eed + index);
  const hue = (index * 37) % 360;
  const sky = [
    [40 + (hue % 90), 80 + (hue % 60), 160 + (hue % 80)],
    [230, 170 + (hue % 60), 120 + (hue % 90)],
  ];
  const sun = { x: 0.2 + (index % 5) * 0.15, y: 0.2 + (index % 3) * 0.08, r: 0.05 };
  const clouds = noise(index * 3 + 1, 5);
  const rock = noise(index * 3 + 2, 7);
  // Nearest first: a pixel belongs to the first ridge it lies below.
  const ridges = [0.8, 0.66, 0.52].map((base, layer) => ({
    base,
    color: [[70, 92, 58], [92, 104, 96], [120, 128, 140]][layer].map((channel) => channel + ((hue * (layer + 1)) % 30)),
    waves: [1, 2, 3].map(() => ({
      frequency: 2 + (next() % 9),
      amplitude: 0.01 + (next() % 40) / 1000,
      phase: (next() % 628) / 100,
    })),
  }));
  return png(IMAGE_WIDTH, IMAGE_HEIGHT, (x, y) => {
    const u = x / IMAGE_WIDTH;
    const v = y / IMAGE_HEIGHT;
    const grain = (next() % 16) - 8;
    for (const [layer, ridge] of ridges.entries()) {
      let top = ridge.base;
      for (const wave of ridge.waves) top += wave.amplitude * Math.sin(u * wave.frequency * Math.PI + wave.phase);
      top += (rock(u * 40, layer * 7) - 0.5) * 0.03;
      if (v > top) {
        const texture = (rock(u * 60 + layer * 13, v * 60) - 0.5) * (110 - layer * 30);
        const shade = 1 - (v - top) * 0.6;
        return ridge.color.map((channel) => clamp(channel * shade + texture + grain));
      }
    }
    const distance = Math.hypot((u - sun.x) * 1.5, v - sun.y);
    const glow = Math.max(0, 1 - distance / sun.r) * 255;
    const cloud = Math.max(0, clouds(u * 6, v * 14) - 0.45) * 2.2 * 255 * (1 - v);
    return sky[0].map((top, channel) => clamp(top + (sky[1][channel] - top) * v + glow + cloud + grain));
  });
}

mkdirSync(GALLERY, { recursive: true });
mkdirSync(FILES, { recursive: true });

for (let index = 1; index <= IMAGES; index++) {
  const path = join(GALLERY, `landscape-${String(index).padStart(2, "0")}.png`);
  if (existsSync(path)) continue;
  writeFileSync(path, landscape(index));
  console.log(`wrote ${path}`);
}

const listing = [];
for (const [index, download] of DOWNLOADS.entries()) {
  const next = random(0xb10b + index);
  const bytes = Buffer.alloc(download.size);
  for (let offset = 0; offset < bytes.length; offset += 4) bytes.writeUInt32LE(next(), offset);
  const path = join(FILES, download.name);
  if (!existsSync(path)) {
    writeFileSync(path, bytes);
    console.log(`wrote ${path}`);
  }
  listing.push({
    path: `/files/${download.name}`,
    size: download.size,
    sha256: createHash("sha256").update(bytes).digest("hex"),
  });
}
writeFileSync(join(FILES, "index.json"), JSON.stringify(listing, null, 2) + "\n");
