/**
 * Row drawers for core/templates/ui/data_table.html.
 *
 * One delegated listener on the document handles every table, including ones
 * swapped in later. The toggle buttons stay hidden, and the drawers stay open,
 * until the bundle runs (see `.table-drawer-toggle` in main.css).
 */

/** Attribute on each drawer toggle button. */
export const TOGGLE_ATTRIBUTE = "data-drawer-toggle";

/** Attribute set on a drawer row while it is open. */
export const OPEN_ATTRIBUTE = "data-open";

/**
 * Opens or closes the drawer controlled by the clicked toggle button.
 *
 * @param event - A click anywhere in the document.
 */
export function handleToggleClick(event: Event): void {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const button = target.closest(`[${TOGGLE_ATTRIBUTE}]`);
  const drawerId = button?.getAttribute("aria-controls");
  if (!button || !drawerId) {
    return;
  }
  const drawer = button.ownerDocument.getElementById(drawerId);
  if (!drawer) {
    return;
  }
  const open = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(open));
  drawer.toggleAttribute(OPEN_ATTRIBUTE, open);
}

/**
 * Starts listening for drawer toggle clicks.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initTableDrawers(doc: Document = document): void {
  doc.addEventListener("click", handleToggleClick);
}
