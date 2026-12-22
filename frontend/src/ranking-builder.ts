/**
 * Behaviour for the ranking builder (rankings/templates/rankings/builder.html).
 *
 * Each stat row pairs a slider with a number field; this keeps them equal and
 * shows every row's share of the total weight. It also filters the stat picker
 * as the member types. Adding or removing a stat is swapped in place by htmx;
 * the buttons are real submit buttons, so without JavaScript they post the
 * whole page. The page works without it: both inputs are real form
 * fields and the picker lists every stat.
 */

/** Attribute on the builder's root element. */
export const BUILDER_ATTRIBUTE = "data-ranking-builder";

/** Attribute on each row's slider. */
export const SLIDER_ATTRIBUTE = "data-weight-slider";

/** Attribute on each row's number field (the one that is submitted). */
export const NUMBER_ATTRIBUTE = "data-weight-number";

/** Attribute on the element that shows a row's share. */
export const PERCENT_ATTRIBUTE = "data-weight-percent";

/** Attribute on each row. */
export const ROW_ATTRIBUTE = "data-component-row";

/** Attribute on each slice of the share bar, in row order. */
export const SEGMENT_ATTRIBUTE = "data-share-segment";

/** Attribute on the picker's search box. */
export const FILTER_ATTRIBUTE = "data-stat-filter";

/** Attribute the server puts on the element that should take focus after a swap. */
export const AUTOFOCUS_ATTRIBUTE = "data-autofocus";

/** Id of the screen-reader status line that builders with in-place swaps have. */
export const BUILDER_STATUS_ID = "builder-status";

/** What the member last typed in the picker's search box. */
let lastQuery = "";

/**
 * Returns each weight's share of the total, as a percentage.
 *
 * @param weights - The weights; unreadable or non-positive ones count as 0.
 * @returns One percentage per weight, or null for all of them when the total is 0.
 */
export function normalizedPercents(weights: number[]): (number | null)[] {
  const usable = weights.map((w) => (Number.isFinite(w) && w > 0 ? w : 0));
  const total = usable.reduce((sum, w) => sum + w, 0);
  return usable.map((w) => (total > 0 ? (w / total) * 100 : null));
}

/**
 * Returns whether a picker option matches what was typed.
 *
 * @param searchText - The option's lowercase search text.
 * @param query - What the member typed.
 * @returns True when every word of the query appears in the text.
 */
export function matchesQuery(searchText: string, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return words.every((word) => searchText.includes(word));
}

/**
 * Rewrites every row's share, and the share bar, from the current weights.
 *
 * @param root - The builder element.
 */
export function updatePercents(root: ParentNode): void {
  const rows = [...root.querySelectorAll<HTMLElement>(`[${ROW_ATTRIBUTE}]`)];
  const weights = rows.map((row) =>
    Number(row.querySelector<HTMLInputElement>(`[${NUMBER_ATTRIBUTE}]`)?.value),
  );
  const segments = root.querySelectorAll(`[${SEGMENT_ATTRIBUTE}]`);
  let start = 0;
  normalizedPercents(weights).forEach((percent, index) => {
    // The bar is 100 SVG units wide, so a share is its width.
    segments[index]?.setAttribute("x", start.toFixed(2));
    segments[index]?.setAttribute("width", (percent ?? 0).toFixed(2));
    start += percent ?? 0;
    const label = rows[index]?.querySelector<HTMLElement>(`[${PERCENT_ATTRIBUTE}]`);
    if (label) {
      label.textContent = percent === null ? "-" : `${Math.round(percent)}%`;
    }
  });
}

/**
 * Hides picker options and groups that do not match the search box.
 *
 * @param root - The builder element.
 * @param query - What the member typed.
 */
export function filterPicker(root: ParentNode, query: string): void {
  let shown = 0;
  root.querySelectorAll<HTMLElement>("[data-stat-group]").forEach((group) => {
    let groupShown = 0;
    group.querySelectorAll<HTMLElement>("[data-stat-option]").forEach((option) => {
      const match = matchesQuery(option.dataset["searchText"] ?? "", query);
      option.hidden = !match;
      groupShown += match ? 1 : 0;
    });
    group.hidden = groupShown === 0;
    shown += groupShown;
  });
  root.querySelector<HTMLElement>("[data-stat-empty]")?.classList.toggle("hidden", shown > 0);
}

/**
 * Handles typing in a slider, a number field or the picker's search box.
 *
 * @param event - An input event from inside the builder.
 * @param root - The builder element.
 */
export function handleInput(event: Event, root: ParentNode): void {
  const target = event.target;
  if (!(target instanceof HTMLInputElement)) {
    return;
  }
  if (target.hasAttribute(FILTER_ATTRIBUTE)) {
    // Searching is not a change to the recipe, so keep htmx from previewing.
    event.stopPropagation();
    lastQuery = target.value;
    filterPicker(root, target.value);
    return;
  }
  const row = target.closest<HTMLElement>(`[${ROW_ATTRIBUTE}]`);
  if (!row) {
    return;
  }
  const slider = row.querySelector<HTMLInputElement>(`[${SLIDER_ATTRIBUTE}]`);
  const number = row.querySelector<HTMLInputElement>(`[${NUMBER_ATTRIBUTE}]`);
  if (!slider || !number) {
    return;
  }
  if (target === slider) {
    number.value = slider.value;
  } else if (target === number) {
    slider.value = number.value;
  }
  updatePercents(root);
}

/**
 * Keeps Enter in the picker's search box from saving the form.
 *
 * @param event - A keydown inside the builder.
 */
export function handleKeydown(event: KeyboardEvent): void {
  const target = event.target;
  if (
    event.key === "Enter" &&
    target instanceof HTMLInputElement &&
    target.hasAttribute(FILTER_ATTRIBUTE)
  ) {
    event.preventDefault();
  }
}

/**
 * Settles the stat builder after htmx swaps in a changed stats section.
 *
 * The search box is new, so it gets back what was typed and the picker is
 * filtered again.
 *
 * @param root - The builder element.
 */
export function afterSwap(root: ParentNode): void {
  const filter = root.querySelector<HTMLInputElement>(`[${FILTER_ATTRIBUTE}]`);
  if (filter && lastQuery) {
    filter.value = lastQuery;
    filterPicker(root, lastQuery);
  }
  updatePercents(root);
}

/**
 * Moves focus to the element the server marked after an htmx swap, without
 * scrolling, so the member keeps their place. Used by every builder whose
 * add and remove buttons swap in place (stats, game points, stages).
 *
 * @param doc - The document to look in. Defaults to the current page.
 */
export function initBuilderFocus(doc: Document = document): void {
  if (!doc.getElementById(BUILDER_STATUS_ID)) {
    return;
  }
  doc.addEventListener("htmx:after:swap", () => {
    const target = doc.querySelector<HTMLElement>(`[${AUTOFOCUS_ATTRIBUTE}]`);
    if (!target) {
      return;
    }
    // The mark is used once. Left in place, the next swap (the live preview
    // lands while the member is typing) would pull focus out of their field.
    target.removeAttribute(AUTOFOCUS_ATTRIBUTE);
    target.focus({ preventScroll: true });
  });
}

/**
 * Wires the builder on the page, if there is one.
 *
 * @param doc - The document to look in. Defaults to the current page.
 */
export function initRankingBuilder(doc: Document = document): void {
  const root = doc.querySelector<HTMLElement>(`[${BUILDER_ATTRIBUTE}]`);
  if (!root) {
    return;
  }
  // Capture phase, so the search box's input never reaches htmx on the form.
  root.addEventListener("input", (event) => handleInput(event, root), true);
  root.addEventListener("keydown", handleKeydown);
  // On the document: an outerHTML swap may fire the event outside the old node.
  doc.addEventListener("htmx:after:swap", () => afterSwap(root));
}
