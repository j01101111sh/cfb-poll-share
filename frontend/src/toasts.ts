/**
 * Dismiss buttons for toasts rendered by core/templates/ui/toast.html.
 *
 * One delegated listener on the document handles every toast, including ones
 * added to the page later. The buttons stay hidden until the bundle runs.
 */

/** Attribute on each toast's dismiss button. */
export const DISMISS_ATTRIBUTE = "data-toast-dismiss";

/** Attribute on each toast's root element. */
export const TOAST_ATTRIBUTE = "data-toast";

/**
 * Removes the toast that contains the clicked dismiss button, if any.
 *
 * @param event - A click anywhere in the document.
 */
export function handleDismissClick(event: Event): void {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const button = target.closest(`[${DISMISS_ATTRIBUTE}]`);
  button?.closest(`[${TOAST_ATTRIBUTE}]`)?.remove();
}

/**
 * Starts listening for dismiss clicks.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initToasts(doc: Document = document): void {
  doc.addEventListener("click", handleDismissClick);
}
