/**
 * Keeps dependent filters in step (#569).
 *
 * Changing a select marked `data-resubmit` submits its form straight away, so
 * the page can rebuild the other filter's options (a division narrows the
 * conference list, a conference narrows the division list). Without
 * JavaScript the Apply button does the same job.
 */

/** Attribute on each select that re-applies the filters when it changes. */
export const RESUBMIT_ATTRIBUTE = "data-resubmit";

/**
 * Submits the form of a changed `data-resubmit` select.
 *
 * @param event - The change event.
 */
export function handleChange(event: Event): void {
  const target = event.target;
  if (!(target instanceof HTMLSelectElement) || !target.hasAttribute(RESUBMIT_ATTRIBUTE)) {
    return;
  }
  target.form?.requestSubmit();
}

/**
 * Listens for changes on the whole document, so swapped-in content works.
 *
 * @param doc - The document to listen on. Defaults to the current page.
 */
export function initFilterSync(doc: Document = document): void {
  doc.addEventListener("change", handleChange);
}
