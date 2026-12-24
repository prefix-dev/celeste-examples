// Shared by chat.html and send.html: picking an image, and the preview of a message.

let photo = null; // As a JPEG in base64.

// Scaled here, so the full size of a phone's photo never travels to the device.
async function scalePhoto(file) {
  const image = await createImageBitmap(file).catch(() => {
    throw new Error("Your browser can't open that image. Try a JPEG or PNG.");
  });
  const scale = Math.min(600 / image.width, 400 / image.height);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  const context = canvas.getContext("2d");
  // JPEG has no transparency.
  context.fillStyle = "white";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.imageSmoothingQuality = "high";
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.9).split(",")[1];
}

function removePhoto() {
  photo = null;
  document.getElementById("photo").value = "";
  document.getElementById("remove-photo").hidden = true;
  document.getElementById("text").required = true;
}

// Calls `changed` after an image is picked or removed, with an error if it could not be opened.
function onPhoto(changed) {
  const input = document.getElementById("photo");
  input.addEventListener("change", async () => {
    const [file] = input.files;
    if (!file) return;
    try {
      photo = await scalePhoto(file);
      document.getElementById("remove-photo").hidden = false;
      document.getElementById("text").required = false;
      changed();
    } catch (error) {
      removePhoto();
      changed(error);
    }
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
