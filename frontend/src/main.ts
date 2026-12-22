/**
 * Main entry point, loaded as a module on every page.
 *
 * It marks the document as scripted, so templates can style progressive
 * enhancements with `html.js` (Tailwind's `in-[.js]:` variant) without an
 * inline script, and wires the base layout's toasts, copy buttons, the
 * data table's row drawers, the dropdown menus and the search box.
 */

import "htmx.org";

import { initBuilderSteps } from "./builder-steps.ts";
import { initCheckAll } from "./check-all.ts";
import { initCopyButtons } from "./copy.ts";
import { initFilterSync } from "./filter-sync.ts";
import { initFormulaBuilder } from "./formula-builder.ts";
import { initMenus } from "./menu.ts";
import { initPriorFields } from "./prior-fields.ts";
import { initBuilderFocus, initRankingBuilder } from "./ranking-builder.ts";
import { initReorderLists } from "./reorder-list.ts";
import { initSearchBoxes } from "./search.ts";
import { initShareImages } from "./share-image.ts";
import { initTableDrawers } from "./table-drawers.ts";
import { initToasts } from "./toasts.ts";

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
initToasts();
initCopyButtons();
initCheckAll();
initTableDrawers();
initSearchBoxes();
initRankingBuilder();
initBuilderSteps();
initBuilderFocus();
initFormulaBuilder();
initFilterSync();
initPriorFields();
initReorderLists();
initShareImages();
initMenus();
