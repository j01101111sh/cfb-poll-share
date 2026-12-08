/**
 * Keyboard support for the team and player search box.
 *
 * The input is a combobox (see stats/templates/stats/search_form.html). htmx
 * fills the results element as the user types; this script opens it when it
 * has content, moves the active option with the arrow keys, follows the active
 * link on Enter and closes on Escape or an outside click.
 */

/** Attribute on each search form. */
export const FORM_ATTRIBUTE = "data-search";

/** Attribute on each search input. */
export const INPUT_ATTRIBUTE = "data-search-input";

/** Attribute on the floating results element. */
export const RESULTS_ATTRIBUTE = "data-search-results";

/** Attribute on each result row. */
export const OPTION_ATTRIBUTE = "data-search-option";

/**
 * Returns the index the arrow key lands on, wrapping at both ends.
 *
 * @param current - The active index, or -1 when nothing is active.
 * @param count - How many options there are.
 * @param key - "ArrowDown" or "ArrowUp".
 * @returns The new index, or -1 when there are no options.
 */
export function nextIndex(current: number, count: number, key: string): number {
  if (count === 0) {
    return -1;
  }
  if (key === "ArrowDown") {
    return current + 1 >= count ? 0 : current + 1;
  }
  return current <= 0 ? count - 1 : current - 1;
}

/**
 * Wires one search form's keyboard handling and open/close state.
 *
 * @param form - The element carrying `data-search`.
 */
export function initSearch(form: HTMLElement): void {
  const input = form.querySelector<HTMLInputElement>(`[${INPUT_ATTRIBUTE}]`);
  const results = form.querySelector<HTMLElement>(`[${RESULTS_ATTRIBUTE}]`);
  if (input === null || results === null) {
    return;
  }

  const options = (): HTMLElement[] => [
    ...results.querySelectorAll<HTMLElement>(`[${OPTION_ATTRIBUTE}]`),
  ];
  const activeIndex = (): number =>
    options().findIndex((o) => o.getAttribute("aria-selected") === "true");

  const setOpen = (open: boolean): void => {
    results.toggleAttribute("data-open", open);
    input.setAttribute("aria-expanded", String(open));
    if (!open) {
      input.removeAttribute("aria-activedescendant");
      options().forEach((o) => o.removeAttribute("aria-selected"));
    }
  };

  const activate = (index: number): void => {
    options().forEach((o, i) => {
      if (i === index) {
        o.setAttribute("aria-selected", "true");
        input.setAttribute("aria-activedescendant", o.id);
        o.scrollIntoView({ block: "nearest" });
      } else {
        o.removeAttribute("aria-selected");
      }
    });
  };

  // htmx replaces the results' children; open whenever there is something to show.
  new MutationObserver(() => {
    setOpen((results.textContent ?? "").trim() !== "");
  }).observe(results, { childList: true, subtree: true });

  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (options().length === 0) {
        return;
      }
      event.preventDefault();
      setOpen(true);
      activate(nextIndex(activeIndex(), options().length, event.key));
    } else if (event.key === "Enter") {
      const link = options()[activeIndex()];
      if (link instanceof HTMLAnchorElement) {
        event.preventDefault();
        link.click();
      }
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  });

  document.addEventListener("click", (event) => {
    if (event.target instanceof Node && !form.contains(event.target)) {
      setOpen(false);
    }
  });
}

/**
 * Wires every search form on the page.
 *
 * @param doc - The document to search. Defaults to the current page.
 */
export function initSearchBoxes(doc: Document = document): void {
  doc.querySelectorAll<HTMLElement>(`[${FORM_ATTRIBUTE}]`).forEach(initSearch);
}
