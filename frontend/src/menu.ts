/**
 * Dropdown menus built on `<details data-menu>`.
 *
 * The browser already opens and closes them without this script. It adds what a
 * disclosure lacks as a menu: Escape closes it and returns focus to the button,
 * a click or Tab outside closes it, the arrow keys move between the links and the
 * button's `aria-expanded` follows the state.
 */

/** Attribute marking a `<details>` element as a dropdown menu. */
export const MENU_ATTRIBUTE = "data-menu";

/**
 * Handles Escape and the arrow keys pressed inside a menu.
 *
 * @param event - A key press inside the menu.
 */
export function handleMenuKey(event: KeyboardEvent): void {
  const menu = event.currentTarget;
  if (!(menu instanceof HTMLDetailsElement) || !menu.open) {
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    menu.open = false;
    menu.querySelector("summary")?.focus();
    return;
  }
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") {
    return;
  }
  const links = [...menu.querySelectorAll<HTMLAnchorElement>("a[href]")];
  if (links.length === 0) {
    return;
  }
  event.preventDefault();
  const current = links.findIndex((link) => link === menu.ownerDocument.activeElement);
  let next = event.key === "ArrowDown" ? current + 1 : current - 1;
  if (current === -1) {
    next = event.key === "ArrowDown" ? 0 : links.length - 1;
  }
  links[(next + links.length) % links.length]?.focus();
}

/**
 * Closes a menu when keyboard focus moves to something outside it.
 *
 * @param event - Focus leaving an element inside the menu.
 */
export function handleMenuFocusOut(event: FocusEvent): void {
  const menu = event.currentTarget;
  // A null target is a click on empty space, which the click listener handles.
  if (menu instanceof HTMLDetailsElement && event.relatedTarget instanceof Node) {
    if (!menu.contains(event.relatedTarget)) {
      menu.open = false;
    }
  }
}

/**
 * Wires every menu in the document.
 *
 * @param doc - The document to search. Defaults to the current page.
 */
export function initMenus(doc: Document = document): void {
  const menus = [...doc.querySelectorAll<HTMLDetailsElement>(`details[${MENU_ATTRIBUTE}]`)];
  for (const menu of menus) {
    const button = menu.querySelector("summary");
    const sync = (): void => button?.setAttribute("aria-expanded", String(menu.open));
    sync();
    menu.addEventListener("toggle", sync);
    menu.addEventListener("keydown", handleMenuKey);
    menu.addEventListener("focusout", handleMenuFocusOut);
  }
  doc.addEventListener("click", (event) => {
    for (const menu of menus) {
      if (menu.open && event.target instanceof Node && !menu.contains(event.target)) {
        menu.open = false;
      }
    }
  });
}
