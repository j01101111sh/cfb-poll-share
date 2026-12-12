/**
 * "Download PNG" for a shareable image card.
 *
 * Group chats such as iMessage and WhatsApp do not show SVG, so the page turns
 * the card into a PNG in the browser: the same-origin SVG is drawn on a canvas
 * at twice its size and saved as a file. No server-side imaging library is
 * needed. The button stays hidden until the bundle runs.
 */

/** Attribute on the panel that holds a preview image and a PNG button. */
export const PANEL_ATTRIBUTE = "data-share-image";

/** Attribute on the preview <img> whose picture is converted. */
export const PREVIEW_ATTRIBUTE = "data-share-image-preview";

/** Attribute on the button that saves the PNG. */
export const PNG_BUTTON_ATTRIBUTE = "data-share-image-png";

/** Pixels per SVG unit in the PNG, so text stays sharp on a phone. */
export const PNG_SCALE = 2;

/**
 * Builds the file name for the saved PNG from the picture's URL.
 *
 * @param src - The image URL, such as `/r/abc/image/?top=10`.
 * @returns A name like `abc-image.png`.
 */
export function pngName(src: string): string {
  const path = src.split("?")[0] ?? "";
  const parts = path.split("/").filter((part) => part !== "");
  return `${parts.slice(-2).join("-") || "card"}.png`;
}

/**
 * Draws the preview onto a canvas and returns it as PNG data.
 *
 * @param image - A loaded <img> showing the SVG card.
 * @returns A promise of the PNG blob.
 */
export function renderPng(image: HTMLImageElement): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = (image.naturalWidth || 720) * PNG_SCALE;
  canvas.height = (image.naturalHeight || 720) * PNG_SCALE;
  const context = canvas.getContext("2d");
  if (context === null) {
    return Promise.reject(new Error("Canvas is not available."));
  }
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob === null) {
        reject(new Error("The picture could not be converted."));
      } else {
        resolve(blob);
      }
    }, "image/png");
  });
}

/**
 * Saves a blob by clicking a temporary link.
 *
 * @param blob - The file contents.
 * @param name - The file name to save under.
 */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/**
 * Handles a click on a PNG button.
 *
 * @param event - A click anywhere in the document.
 * @returns A promise that settles once the save attempt is done.
 */
export async function handlePngClick(event: Event): Promise<void> {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const button = target.closest<HTMLElement>(`[${PNG_BUTTON_ATTRIBUTE}]`);
  const image = button
    ?.closest(`[${PANEL_ATTRIBUTE}]`)
    ?.querySelector<HTMLImageElement>(`[${PREVIEW_ATTRIBUTE}]`);
  if (!button || !image) {
    return;
  }
  try {
    await image.decode();
    saveBlob(await renderPng(image), pngName(image.getAttribute("src") ?? ""));
  } catch {
    // The picture is still on the page: people can save it or use the SVG link.
    button.textContent = "PNG failed, use the SVG";
  }
}

/**
 * Starts listening for clicks on PNG buttons.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initShareImages(doc: Document = document): void {
  doc.addEventListener("click", (event) => {
    void handlePngClick(event);
  });
}
