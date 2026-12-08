/**
 * Behaviour for the formula builder (rankings/templates/rankings/formula.html).
 *
 * The page works without it: the formula is a plain text field and the stat
 * names are listed to type. With it, the stat list filters as the member
 * types, and each stat gets an Insert button that puts its name into the
 * formula at the cursor.
 */

import { FILTER_ATTRIBUTE, filterPicker } from "./ranking-builder.ts";

/** Attribute on the builder's root element. */
export const FORMULA_BUILDER_ATTRIBUTE = "data-formula-builder";

/** Attribute on each Insert button; its value is the name to insert. */
export const INSERT_ATTRIBUTE = "data-insert-stat";

/** Id Django gives the formula field. */
export const FORMULA_FIELD_ID = "id_formula";

/**
 * Returns the formula text after inserting a stat name at the selection.
 *
 * @param text - The current formula.
 * @param start - Where the selection starts.
 * @param end - Where the selection ends.
 * @param name - The stat name to insert.
 * @returns The new text and where the cursor belongs after the name.
 */
export function insertName(
  text: string,
  start: number,
  end: number,
  name: string,
): { text: string; cursor: number } {
  const before = text.slice(0, start);
  const after = text.slice(end);
  // A name next to a letter, digit or dot would run into it and become another name.
  const lead = /[A-Za-z0-9_.]$/.test(before) ? " " : "";
  const trail = /^[A-Za-z0-9_.]/.test(after) ? " " : "";
  const inserted = `${lead}${name}${trail}`;
  return { text: `${before}${inserted}${after}`, cursor: before.length + inserted.length };
}

/**
 * Inserts a stat name into the formula field and tells htmx the field changed.
 *
 * @param field - The formula text area.
 * @param name - The stat name to insert.
 */
export function insertIntoField(field: HTMLTextAreaElement, name: string): void {
  const { text, cursor } = insertName(field.value, field.selectionStart, field.selectionEnd, name);
  field.value = text;
  field.setSelectionRange(cursor, cursor);
  field.focus();
  // A bubbling input event makes htmx refresh the preview.
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * Wires the formula builder on the page, if there is one.
 *
 * @param doc - The document to look in. Defaults to the current page.
 */
export function initFormulaBuilder(doc: Document = document): void {
  const root = doc.querySelector<HTMLElement>(`[${FORMULA_BUILDER_ATTRIBUTE}]`);
  if (!root) {
    return;
  }
  root.querySelectorAll<HTMLElement>(`[${INSERT_ATTRIBUTE}]`).forEach((button) => {
    button.hidden = false;
  });
  root.addEventListener(
    "input",
    (event) => {
      const target = event.target;
      if (target instanceof HTMLInputElement && target.hasAttribute(FILTER_ATTRIBUTE)) {
        // Searching is not a change to the recipe, so keep htmx from previewing.
        event.stopPropagation();
        filterPicker(root, target.value);
      }
    },
    true,
  );
  root.addEventListener("keydown", (event) => {
    const target = event.target;
    if (
      event.key === "Enter" &&
      target instanceof HTMLInputElement &&
      target.hasAttribute(FILTER_ATTRIBUTE)
    ) {
      event.preventDefault();
    }
  });
  root.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    const button = target.closest<HTMLElement>(`[${INSERT_ATTRIBUTE}]`);
    const field = doc.getElementById(FORMULA_FIELD_ID);
    if (button && field instanceof HTMLTextAreaElement) {
      insertIntoField(field, button.getAttribute(INSERT_ATTRIBUTE) ?? "");
    }
  });
}
