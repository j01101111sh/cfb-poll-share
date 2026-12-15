/**
 * "Check all" and "Check none" buttons for a group of checkboxes.
 *
 * A button carries `data-check-all="<name>"` or `data-check-none="<name>"`,
 * the `name` of the checkboxes to set inside the button's own form. One
 * delegated listener handles every button. The buttons stay hidden until the
 * bundle runs, so without JavaScript people tick the boxes by hand.
 */

/** Attribute on a button that ticks every checkbox of the named group. */
export const CHECK_ALL_ATTRIBUTE = "data-check-all";

/** Attribute on a button that clears every checkbox of the named group. */
export const CHECK_NONE_ATTRIBUTE = "data-check-none";

/**
 * Sets every checkbox of a named group in the button's form.
 *
 * @param event - A click anywhere in the document.
 */
export function handleCheckClick(event: Event): void {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const button = target.closest<HTMLElement>(
    `[${CHECK_ALL_ATTRIBUTE}],[${CHECK_NONE_ATTRIBUTE}]`,
  );
  const form = button?.closest("form");
  if (button === null || button === undefined || !form) {
    return;
  }
  const checked = button.hasAttribute(CHECK_ALL_ATTRIBUTE);
  const name =
    button.getAttribute(CHECK_ALL_ATTRIBUTE) ?? button.getAttribute(CHECK_NONE_ATTRIBUTE) ?? "";
  for (const box of form.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')) {
    if (box.name === name) {
      box.checked = checked;
    }
  }
}

/**
 * Starts listening for clicks on check all and check none buttons.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initCheckAll(doc: Document = document): void {
  doc.addEventListener("click", handleCheckClick);
}
