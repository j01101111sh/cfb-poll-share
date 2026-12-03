/**
 * Copy buttons for text shown elsewhere on the page, such as an invite link.
 *
 * A button carries `data-copy-target="<id>"`, the id of an <input> or element
 * whose text it copies. One delegated listener handles every button. The
 * buttons stay hidden until the bundle runs, so without JavaScript people
 * select the text by hand.
 */

/** Attribute on a copy button naming the element to copy from. */
export const COPY_ATTRIBUTE = "data-copy-target";

/** Optional attribute on the button: the label to flash after copying. */
export const COPIED_LABEL_ATTRIBUTE = "data-copied-label";

/** How long the "Copied" label stays, in milliseconds. */
export const COPIED_LABEL_MS = 2000;

/**
 * Reads the text to copy from an input or any other element.
 *
 * @param source - The element a copy button points at.
 * @returns The input's value, or the element's text.
 */
export function textOf(source: Element): string {
  if (source instanceof HTMLInputElement || source instanceof HTMLTextAreaElement) {
    return source.value;
  }
  return source.textContent?.trim() ?? "";
}

/**
 * Copies text from the element the clicked button points at.
 *
 * @param event - A click anywhere in the document.
 * @returns A promise that settles once the copy attempt is done.
 */
export async function handleCopyClick(event: Event): Promise<void> {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const button = target.closest<HTMLElement>(`[${COPY_ATTRIBUTE}]`);
  if (button === null) {
    return;
  }
  const source = document.getElementById(button.getAttribute(COPY_ATTRIBUTE) ?? "");
  if (source === null) {
    return;
  }
  try {
    await navigator.clipboard.writeText(textOf(source));
  } catch {
    // Clipboard blocked: select the text so a manual copy is one keystroke.
    if (source instanceof HTMLInputElement) {
      source.select();
    }
    return;
  }
  const copiedLabel = button.getAttribute(COPIED_LABEL_ATTRIBUTE);
  if (copiedLabel === null) {
    return;
  }
  const original = button.textContent;
  button.textContent = copiedLabel;
  setTimeout(() => {
    button.textContent = original;
  }, COPIED_LABEL_MS);
}

/**
 * Starts listening for clicks on copy buttons.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initCopyButtons(doc: Document = document): void {
  doc.addEventListener("click", (event) => {
    void handleCopyClick(event);
  });
}
