// Shared by chat.html and send.html: taking or picking an image, its filter, and the preview of a message.

const DISPLAY = { width: 600, height: 400 };

let photo = null; // What is sent: a JPEG in base64, with the filter applied.
let original = null; // The same image as a canvas, without the filter.

// A filter with `inks` replaces the shades of the image, from dark to light, by those colors: blended,
// or in flat areas. The colors are those of PHOTO_INKS in display.py, so flat areas get no dots.
const [BLACK, BLUE, RED, YELLOW, WHITE] = [[0, 0, 0], [30, 29, 174], [205, 36, 37], [231, 222, 35], [255, 255, 255]];
const FILTERS = {
  original: { label: "Original" },
  vivid: { label: "Vivid", vivid: true },
  mono: { label: "Mono", inks: [BLACK, WHITE] },
  sunset: { label: "Sunset", inks: [BLUE, RED, YELLOW, WHITE] },
  blueprint: { label: "Blueprint", inks: [BLUE, WHITE] },
  pop: { label: "Pop", inks: [BLUE, RED, YELLOW, WHITE], flat: true },
};

function newCanvas(width, height) {
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [width, height];
  const context = canvas.getContext("2d");
  // JPEG has no transparency.
  context.fillStyle = "white";
  context.fillRect(0, 0, width, height);
  context.imageSmoothingQuality = "high";
  return [canvas, context];
}

// Scaled here, so the full size of a phone's photo never travels to the device.
async function openImage(file) {
  const image = await createImageBitmap(file).catch(() => {
    throw new Error("Your browser can't open that image. Try a JPEG or PNG.");
  });
  const scale = Math.min(DISPLAY.width / image.width, DISPLAY.height / image.height);
  const size = [image.width, image.height].map((side) => Math.max(1, Math.round(side * scale)));
  const [canvas, context] = newCanvas(...size);
  context.drawImage(image, 0, 0, ...size);
  image.close();
  return canvas;
}

// The middle of `source`, filling `width` by `height`.
function crop(source, sourceWidth, sourceHeight, width, height) {
  const scale = Math.max(width / sourceWidth, height / sourceHeight);
  const [w, h] = [sourceWidth * scale, sourceHeight * scale];
  const [canvas, context] = newCanvas(width, height);
  context.drawImage(source, (width - w) / 2, (height - h) / 2, w, h);
  return canvas;
}

const brightness = (r, g, b) => 0.299 * r + 0.587 * g + 0.114 * b;

// The color for each of the 256 shades. The darkest and lightest 2% of the image become the first and
// last ink, because a webcam in a dim room uses few shades.
function shadesToInks(pixels, { inks, flat }) {
  const counts = new Uint32Array(256);
  for (let i = 0; i < pixels.length; i += 4) counts[Math.round(brightness(pixels[i], pixels[i + 1], pixels[i + 2]))]++;
  const few = (pixels.length / 4) * 0.02;
  let [low, high] = [0, 255];
  for (let seen = counts[0]; seen <= few; seen += counts[low]) low++;
  for (let seen = counts[255]; seen <= few; seen += counts[high]) high--;

  return Array.from({ length: 256 }, (_, shade) => {
    const light = high > low ? Math.min(1, Math.max(0, (shade - low) / (high - low))) : shade / 255;
    if (flat) return inks[Math.min(inks.length - 1, Math.floor(light * inks.length))];
    const from = Math.min(inks.length - 2, Math.floor(light * (inks.length - 1)));
    const part = light * (inks.length - 1) - from;
    return inks[from].map((channel, i) => channel + (inks[from + 1][i] - channel) * part);
  });
}

// Per pixel, because Safari has no `filter` on a canvas.
function applyFilter(source, filter) {
  if (!filter.inks && !filter.vivid) return source;
  const [canvas, context] = newCanvas(source.width, source.height);
  context.drawImage(source, 0, 0);
  const image = context.getImageData(0, 0, canvas.width, canvas.height);
  const pixels = image.data;
  const shades = filter.inks && shadesToInks(pixels, filter);
  for (let i = 0; i < pixels.length; i += 4) {
    const light = brightness(pixels[i], pixels[i + 1], pixels[i + 2]);
    const ink = shades?.[Math.round(light)];
    for (let channel = i; channel < i + 3; channel++) {
      pixels[channel] = ink ? ink[channel - i] : (light + (pixels[channel] - light) * 1.7 - 128) * 1.15 + 128;
    }
  }
  context.putImageData(image, 0, 0);
  return canvas;
}

function chosenFilter() {
  return FILTERS[document.querySelector("#filters input:checked").value];
}

function encodePhoto() {
  photo = applyFilter(original, chosenFilter()).toDataURL("image/jpeg", 0.9).split(",")[1];
}

function usePhoto(canvas) {
  original = canvas;
  encodePhoto();
  // The filters show what they do to this image.
  const small = crop(canvas, canvas.width, canvas.height, 150, 100);
  for (const input of document.querySelectorAll("#filters input")) {
    const shown = input.parentElement.querySelector("canvas");
    shown.getContext("2d").drawImage(applyFilter(small, FILTERS[input.value]), 0, 0);
  }
  document.getElementById("filters").hidden = document.getElementById("remove-photo").hidden = false;
  document.getElementById("text").required = false;
}

function removePhoto() {
  photo = original = null;
  document.getElementById("photo").value = "";
  document.querySelector("#filters input").checked = true;
  document.getElementById("filters").hidden = document.getElementById("remove-photo").hidden = true;
  document.getElementById("text").required = true;
}

const PICKER = `
  <span class="field" id="photo-label">Image</span>
  <div class="actions" role="group" aria-labelledby="photo-label">
    <button id="open-camera" type="button">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3.5L9 4.5h6L16.5 7H20a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1Z"/><circle cx="12" cy="13" r="3.5"/></svg>
      Take a photo
    </button>
    <label class="button"><input id="photo" class="unseen" type="file" accept="image/*">Choose an image</label>
    <button id="remove-photo" type="button" hidden>Remove</button>
  </div>
  <fieldset id="filters" hidden>
    <legend class="field">Filter</legend>
    ${Object.entries(FILTERS).map(([name, { label }]) => `
      <label>
        <input class="unseen" type="radio" name="filter" value="${name}" ${name === "original" ? "checked" : ""}>
        <canvas width="150" height="100"></canvas>${label}
      </label>`).join("")}
  </fieldset>`;

const CAMERA = `
  <div class="viewfinder">
    <video autoplay muted playsinline></video>
    <p role="status"></p>
  </div>
  <div class="controls">
    <button type="button" class="cancel">Cancel</button>
    <button type="button" class="shutter" aria-label="Take the photo"></button>
    <button type="button" class="switch">Switch</button>
  </div>`;

function cameraProblem(error) {
  if (error.name === "NotAllowedError") return "The camera is blocked. Allow it for this page in your browser, and try again.";
  if (error.name === "NotFoundError") return "No camera found. You can choose an image instead.";
  if (error.name === "NotReadableError") return "The camera does not start. Another app may be using it.";
  return `The camera does not start: ${error.message}`;
}

// Returns a function that opens the camera. `taken` gets the photo as a canvas.
function createCamera(taken) {
  const dialog = document.createElement("dialog");
  dialog.id = "camera";
  dialog.setAttribute("aria-label", "Camera");
  dialog.innerHTML = CAMERA;
  document.body.append(dialog);
  const [video, status] = [dialog.querySelector("video"), dialog.querySelector("p")];
  const [shutter, other] = [dialog.querySelector(".shutter"), dialog.querySelector(".switch")];
  let stream = null;
  let cameras = [];
  let latest = 0;

  function stop() {
    latest++;
    stream?.getTracks().forEach((track) => track.stop());
    stream = video.srcObject = null;
    shutter.disabled = other.disabled = true;
  }

  async function start(which) {
    // Before opening another one, because many phones open one camera at a time.
    stop();
    const mine = latest;
    status.textContent = "Starting the camera…";
    try {
      const opened = await navigator.mediaDevices.getUserMedia({
        video: { ...which, width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      // Closed while the browser asked for permission.
      if (mine !== latest) return opened.getTracks().forEach((track) => track.stop());
      stream = opened;
      video.srcObject = stream;
      // Like a mirror, except for the camera on the back. The photo itself is not mirrored.
      video.classList.toggle("mirrored", stream.getVideoTracks()[0].getSettings().facingMode !== "environment");
      await video.play();
      const devices = await navigator.mediaDevices.enumerateDevices();
      if (mine !== latest) return;
      cameras = devices.filter((device) => device.kind === "videoinput").map((device) => device.deviceId);
      other.style.visibility = cameras.length > 1 ? "visible" : "hidden";
      shutter.disabled = other.disabled = false;
      status.textContent = "";
      shutter.focus();
    } catch (error) {
      if (mine !== latest) return;
      stop();
      // Stays possible, for when only this camera is in use.
      other.disabled = cameras.length < 2;
      status.textContent = cameraProblem(error);
    }
  }

  let current = null;
  other.addEventListener("click", () => {
    current = stream?.getVideoTracks()[0].getSettings().deviceId ?? current;
    current = cameras[(cameras.indexOf(current) + 1) % cameras.length];
    start({ deviceId: { exact: current } });
  });
  shutter.addEventListener("click", () => {
    const canvas = crop(video, video.videoWidth, video.videoHeight, DISPLAY.width, DISPLAY.height);
    dialog.close();
    taken(canvas);
  });
  dialog.querySelector(".cancel").addEventListener("click", () => dialog.close());
  // Escape closes it too.
  dialog.addEventListener("close", stop);

  return () => {
    other.style.visibility = "hidden";
    dialog.showModal();
    start({ facingMode: "user" });
  };
}

// Fills #photo-picker. Calls `changed` after an image or its filter changed, with an error if the image
// could not be opened.
function onPhoto(changed) {
  document.getElementById("photo-picker").innerHTML = PICKER;
  const input = document.getElementById("photo");
  const openCamera = createCamera((canvas) => {
    input.value = "";
    usePhoto(canvas);
    changed();
  });

  document.getElementById("open-camera").addEventListener("click", () => {
    // Browsers only give a page the camera over https or on this computer.
    if (navigator.mediaDevices) openCamera();
    else changed(new Error("Your browser only allows the camera on a page with https. You can choose an image instead."));
  });
  input.addEventListener("change", async () => {
    const [file] = input.files;
    if (!file) return;
    try {
      usePhoto(await openImage(file));
      changed();
    } catch (error) {
      removePhoto();
      changed(error);
    }
  });
  document.getElementById("filters").addEventListener("change", () => {
    encodePhoto();
    changed();
  });
  document.getElementById("remove-photo").addEventListener("click", () => {
    removePhoto();
    changed();
  });
}

let latestPreview = 0;
async function showPreview(message) {
  const mine = ++latestPreview;
  const response = await fetch("/preview.png", { method: "POST", body: JSON.stringify(message) }).catch(() => null);
  if (!response?.ok) return;
  const png = await response.blob();
  // A slower, older preview must not replace a newer one.
  if (mine !== latestPreview) return;
  const preview = document.getElementById("preview");
  URL.revokeObjectURL(preview.src);
  preview.src = URL.createObjectURL(png);
}
