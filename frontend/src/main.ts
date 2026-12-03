/**
 * Main entry point, loaded as a module on every page.
 *
 * Page behaviour is added in later issues. For now it only marks the document
 * as scripted, so templates can style progressive enhancements with
 * `html.js` without an inline script.
 */

/** Class added to <html> once the bundle runs. */
export const SCRIPTED_CLASS = "js";

/**
 * Marks the given document as having JavaScript enabled.
 *
 * @param doc - The document to mark. Defaults to the current page.
 */
export function markScripted(doc: Document = document): void {
  doc.documentElement.classList.add(SCRIPTED_CLASS);
}

markScripted();
