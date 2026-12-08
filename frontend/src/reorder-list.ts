/**
 * Reorderable lists: drag with a pointer, or move with buttons.
 *
 * Markup contract (no inline script or style, so it works under the strict CSP):
 *
 * - `data-reorder-root` wraps the page; inside it, `data-reorder-list` is the
 *   `<ol>` or `<ul>` and each child carries `data-reorder-item` (and optionally
 *   `data-reorder-label`, the name spoken when it moves).
 * - A `data-reorder-handle` inside an item starts a drag.
 * - A `data-reorder-move="up"` or `"down"` button inside an item moves it one
 *   place. These are real submit buttons, so without this script they post the
 *   form and the server moves the item; with it the click is handled here.
 * - `data-reorder-position` elements inside an item show its 1-based place.
 * - `data-reorder-status` is a polite live region that announces each move.
 *
 * The order the form posts is the DOM order, so moving the element is the whole
 * change. Other pages (such as the leaderboard column picker) can reuse this
 * by following the same contract.
 */

/** Attribute on the element wrapping a reorderable list and its status line. */
export const ROOT_ATTRIBUTE = "data-reorder-root";

/** Attribute on the list element. */
export const LIST_ATTRIBUTE = "data-reorder-list";

/** Attribute on each item of the list. */
export const ITEM_ATTRIBUTE = "data-reorder-item";

/** Attribute on the drag handle inside an item. */
export const HANDLE_ATTRIBUTE = "data-reorder-handle";

/** Attribute on a move button; its value is `up` or `down`. */
export const MOVE_ATTRIBUTE = "data-reorder-move";

/** Attribute on the element showing an item's position. */
export const POSITION_ATTRIBUTE = "data-reorder-position";

/** Attribute on the live region. */
export const STATUS_ATTRIBUTE = "data-reorder-status";

/** Classes added to an item while it is dragged. */
const DRAGGING_CLASSES = ["opacity-70", "ring-2", "ring-brand"];

/**
 * Returns where an item lands after moving it by some places.
 *
 * @param index - The item's current 0-based index.
 * @param delta - Places to move: negative is up, positive is down.
 * @param length - How many items the list holds.
 * @returns The new index, kept inside the list.
 */
export function movedIndex(index: number, delta: number, length: number): number {
  return Math.min(Math.max(index + delta, 0), Math.max(length - 1, 0));
}

/**
 * Returns the index a dragged item belongs at for a pointer position.
 *
 * @param midpoints - The vertical middle of every *other* item, top to bottom.
 * @param pointerY - The pointer's vertical position, in the same units.
 * @returns How many of the other items sit above the pointer.
 */
export function dropIndex(midpoints: number[], pointerY: number): number {
  return midpoints.filter((middle) => middle < pointerY).length;
}

/**
 * Returns the sentence announced after a move.
 *
 * @param label - The item's name.
 * @param position - Its new 1-based place.
 * @param length - How many items the list holds.
 */
export function moveMessage(label: string, position: number, length: number): string {
  return `${label} moved to position ${position} of ${length}.`;
}

/** Returns the items of a list, in their current order. */
function itemsOf(list: HTMLElement): HTMLElement[] {
  return Array.from(list.querySelectorAll<HTMLElement>(`:scope > [${ITEM_ATTRIBUTE}]`));
}

/** Rewrites every item's visible position from the DOM order. */
function renumber(list: HTMLElement): void {
  itemsOf(list).forEach((item, index) => {
    item.querySelectorAll<HTMLElement>(`[${POSITION_ATTRIBUTE}]`).forEach((el) => {
      el.textContent = String(index + 1);
    });
  });
}

/** Says something to screen readers through the live region, if the page has one. */
function announce(root: HTMLElement, text: string): void {
  const status = root.querySelector<HTMLElement>(`[${STATUS_ATTRIBUTE}]`);
  if (status) {
    status.textContent = text;
  }
}

/**
 * Moves an item to an index in its list and updates numbers and the live region.
 *
 * @returns True if the item changed place.
 */
function placeItem(root: HTMLElement, list: HTMLElement, item: HTMLElement, target: number): boolean {
  const items = itemsOf(list);
  const current = items.indexOf(item);
  if (current === -1 || current === target) {
    return false;
  }
  const others = items.filter((other) => other !== item);
  list.insertBefore(item, others[target] ?? null);
  renumber(list);
  announce(root, moveMessage(item.dataset["reorderLabel"] ?? "Item", target + 1, items.length));
  return true;
}

/** Handles a click on a move button. */
function handleMoveClick(root: HTMLElement, event: Event): void {
  const button = (event.target as Element).closest<HTMLElement>(`[${MOVE_ATTRIBUTE}]`);
  const item = button?.closest<HTMLElement>(`[${ITEM_ATTRIBUTE}]`);
  const list = item?.parentElement;
  if (!button || !item || !list) {
    return;
  }
  // Take over from the form post: the DOM order is what gets submitted.
  event.preventDefault();
  const items = itemsOf(list);
  const delta = button.getAttribute(MOVE_ATTRIBUTE) === "up" ? -1 : 1;
  const target = movedIndex(items.indexOf(item), delta, items.length);
  if (!placeItem(root, list, item, target)) {
    const edge = delta < 0 ? "first" : "last";
    announce(root, `${item.dataset["reorderLabel"] ?? "Item"} is already ${edge}.`);
  }
  // The button moved with its item; keep the keyboard where it was.
  button.focus();
}

/** Starts a pointer drag from a handle. */
function handlePointerDown(root: HTMLElement, event: PointerEvent): void {
  const handle = (event.target as Element).closest<HTMLElement>(`[${HANDLE_ATTRIBUTE}]`);
  const item = handle?.closest<HTMLElement>(`[${ITEM_ATTRIBUTE}]`);
  const list = item?.parentElement;
  if (!handle || !item || !list) {
    return;
  }
  event.preventDefault();
  handle.setPointerCapture(event.pointerId);
  item.classList.add(...DRAGGING_CLASSES);

  const onMove = (move: PointerEvent): void => {
    const others = itemsOf(list).filter((other) => other !== item);
    const middles = others.map((other) => {
      const box = other.getBoundingClientRect();
      return box.top + box.height / 2;
    });
    placeItem(root, list, item, dropIndex(middles, move.clientY));
  };
  const onEnd = (): void => {
    item.classList.remove(...DRAGGING_CLASSES);
    handle.removeEventListener("pointermove", onMove);
    handle.removeEventListener("pointerup", onEnd);
    handle.removeEventListener("pointercancel", onEnd);
  };
  handle.addEventListener("pointermove", onMove);
  handle.addEventListener("pointerup", onEnd);
  handle.addEventListener("pointercancel", onEnd);
}

/**
 * Wires every reorderable list on the page.
 *
 * @param doc - The document to search. Defaults to the current page.
 */
export function initReorderLists(doc: Document = document): void {
  doc.querySelectorAll<HTMLElement>(`[${ROOT_ATTRIBUTE}]`).forEach((root) => {
    root.addEventListener("click", (event) => handleMoveClick(root, event));
    root.addEventListener("pointerdown", (event) => handlePointerDown(root, event));
  });
}
