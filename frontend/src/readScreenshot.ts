import { api, ApiError, type ReadScreenshot } from "./api";

const MAX_EDGE = 2400;

// Shrinks and re-saves the picture as a JPEG. That also drops hidden details, such as where a photo was taken.
export async function toJpeg(file: File): Promise<Blob> {
  const image = await createImageBitmap(file).catch(() => { throw new Error("That file isn’t an image this browser can open."); });
  const scale = Math.min(1, MAX_EDGE / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("That image couldn’t be prepared."))), "image/jpeg", 0.9));
}

const POLL_MS = 2000;
const GIVE_UP_MS = 120_000;
type Read = { status: "pending" } | { status: "failed"; error: string } | ({ status: "done" } & ReadScreenshot);

// Writes how long each step took to the browser's console, to see which one is slow.
function stopwatch() {
  let last = performance.now();
  return (step: string) => {
    const now = performance.now();
    console.info(`Screenshot: ${step} took ${((now - last) / 1000).toFixed(1)}s`);
    last = now;
  };
}

// Azure reads the picture in the background. Where that isn’t set up, the server reads it while we wait.
export async function readPicture(jpeg: Blob): Promise<ReadScreenshot> {
  const took = stopwatch();
  const link = await api<{ id: string; url: string }>("/screenshots/uploads", { method: "POST" }).catch((e) => {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  });
  if (!link) {
    const body = new FormData();
    body.append("file", jpeg, "screenshot.jpg");
    const read = await api<ReadScreenshot>("/screenshots", { method: "POST", body });
    took("read without Azure");
    return read;
  }
  took("upload link");
  const sent = await fetch(link.url, { method: "PUT", body: jpeg, headers: { "x-ms-blob-type": "BlockBlob" } }).catch(() => null);
  if (!sent?.ok) throw new Error("Your screenshot couldn’t be uploaded. Please try again.");
  took("upload");
  for (const end = Date.now() + GIVE_UP_MS; Date.now() < end; ) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    const read = await api<Read>(`/screenshots/${link.id}`).catch((e): Read => {
      if (e instanceof ApiError && e.status < 500) throw e;
      return { status: "pending" }; // a hiccup: the picture is still being read, so ask again
    });
    if (read.status !== "pending") took("queue and Gemini");
    if (read.status === "done") return read;
    if (read.status === "failed") throw new Error(read.error);
  }
  throw new Error("Reading your screenshot is taking too long. Please try again later.");
}
