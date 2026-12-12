/**
 * Shows the prior-season options only when the chosen mode reads them (#571).
 *
 * Inside a `[data-prior-fields]` block, the select marked `data-prior-mode`
 * picks the mode and each wrapper with `data-prior-modes="fixed decaying"`
 * lists the modes that use it. Other wrappers are hidden and their inputs
 * disabled, so a hidden value is neither submitted nor validated. Without
 * JavaScript every option stays visible and the server ignores the ones the
 * mode does not read.
 */

/** Attribute on the block that holds the mode select and its options. */
export const BLOCK_ATTRIBUTE = "data-prior-fields";

/** Attribute on the mode select. */
export const MODE_ATTRIBUTE = "data-prior-mode";

/** Attribute on an option wrapper, listing the modes that read it. */
export const MODES_ATTRIBUTE = "data-prior-modes";

/**
 * Returns whether an option that lists `modes` applies in `mode`.
 *
 * @param modes - Space-separated modes that read the option.
 * @param mode - The selected mode.
 * @returns True when the option applies.
 */
export function appliesIn(modes: string, mode: string): boolean {
  return modes.split(/\s+/).filter(Boolean).includes(mode);
}

/**
 * Hides or shows each option of one block for the select's current mode.
 *
 * @param block - The `[data-prior-fields]` element.
 */
export function updateBlock(block: Element): void {
  const select = block.querySelector<HTMLSelectElement>(`[${MODE_ATTRIBUTE}]`);
  if (select === null) {
    return;
  }
  for (const wrapper of block.querySelectorAll<HTMLElement>(`[${MODES_ATTRIBUTE}]`)) {
    const show = appliesIn(wrapper.getAttribute(MODES_ATTRIBUTE) ?? "", select.value);
    wrapper.hidden = !show;
    for (const input of wrapper.querySelectorAll<HTMLInputElement | HTMLSelectElement>(
      "input, select",
    )) {
      input.disabled = !show;
    }
  }
}

/**
 * Wires every block on the page and keeps it in step with the mode select.
 *
 * @param doc - The document to wire. Defaults to the current page.
 */
export function initPriorFields(doc: Document = document): void {
  for (const block of doc.querySelectorAll(`[${BLOCK_ATTRIBUTE}]`)) {
    updateBlock(block);
    block.addEventListener("change", (event) => {
      if (event.target instanceof HTMLElement && event.target.hasAttribute(MODE_ATTRIBUTE)) {
        updateBlock(block);
      }
    });
  }
}
