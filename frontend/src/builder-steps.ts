/**
 * The stat builder's steps and the tabs of its Stats step
 * (rankings/templates/rankings/builder.html).
 *
 * The server marks the step and tab to show with `data-active`; this moves the
 * mark. Every panel stays in the form, so all fields are still submitted.
 * Without JavaScript every step is shown and the step links jump to it.
 */

/** Attribute on the builder's root element. */
export const STEPS_ATTRIBUTE = "data-builder-steps";

/**
 * Returns the names of the steps, in the order the step links list them.
 *
 * @param root - The builder element.
 */
export function stepNames(root: ParentNode): string[] {
  const links = root.querySelectorAll<HTMLElement>("nav [data-step-link]");
  return [...links].map((link) => link.dataset["stepLink"] ?? "");
}

/**
 * Returns the step `offset` places from `current`, or null past either end.
 *
 * @param names - Step names in order.
 * @param current - The step shown now.
 * @param offset - -1 for the step before, 1 for the step after.
 */
export function neighbour(names: string[], current: string, offset: number): string | null {
  const index = names.indexOf(current);
  return index < 0 ? null : (names[index + offset] ?? null);
}

/** Returns the step shown now. */
function currentStep(root: ParentNode): string {
  const panel = root.querySelector<HTMLElement>("[data-step-panel][data-active]");
  return panel?.dataset["stepPanel"] ?? "";
}

/**
 * Shows one step and settles the step links and the bottom bar.
 *
 * @param root - The builder element.
 * @param name - The step to show.
 */
export function showStep(root: ParentNode, name: string): void {
  root.querySelectorAll<HTMLElement>("[data-step-panel]").forEach((panel) => {
    panel.toggleAttribute("data-active", panel.dataset["stepPanel"] === name);
  });
  root.querySelectorAll<HTMLElement>("nav [data-step-link]").forEach((link) => {
    if (link.dataset["stepLink"] === name) {
      link.setAttribute("aria-current", "step");
    } else {
      link.removeAttribute("aria-current");
    }
  });
  const names = stepNames(root);
  const previous = root.querySelector<HTMLElement>("[data-step-prev]");
  const next = root.querySelector<HTMLElement>("[data-step-next]");
  const save = root.querySelector<HTMLElement>("[data-step-save]");
  // Invisible rather than hidden, so Save does not move between steps.
  previous?.classList.toggle("invisible", neighbour(names, name, -1) === null);
  next?.classList.toggle("invisible", neighbour(names, name, 1) === null);
  // Next is the main action until the last step, where Save is.
  const last = neighbour(names, name, 1) === null;
  save?.classList.toggle("btn-primary", last);
  save?.classList.toggle("btn-secondary", !last);
  next?.classList.toggle("btn-primary", !last);
  next?.classList.toggle("btn-secondary", last);
  root.querySelector<HTMLElement>("[data-preview-strip]")?.toggleAttribute("hidden", name === "review");
}

/**
 * Shows one tab of the Stats step.
 *
 * @param root - The builder element.
 * @param name - The tab to show.
 */
export function showTab(root: ParentNode, name: string): void {
  root.querySelectorAll<HTMLElement>("[data-tab-panel]").forEach((panel) => {
    panel.toggleAttribute("data-active", panel.dataset["tabPanel"] === name);
  });
  root.querySelectorAll<HTMLElement>("[data-tab-link]").forEach((link) => {
    if (link.dataset["tabLink"] === name) {
      link.setAttribute("aria-current", "true");
    } else {
      link.removeAttribute("aria-current");
    }
  });
}

/**
 * Brings an element's step and tab into view, so it can take focus.
 *
 * @param root - The builder element.
 * @param element - An element inside the builder.
 */
export function reveal(root: ParentNode, element: Element): void {
  const step = element.closest<HTMLElement>("[data-step-panel]")?.dataset["stepPanel"];
  const tab = element.closest<HTMLElement>("[data-tab-panel]")?.dataset["tabPanel"];
  if (step) {
    showStep(root, step);
  }
  if (tab) {
    showTab(root, tab);
  }
}

/** Handles a click on a step link, a tab link or Back and Next. */
function handleClick(event: Event, root: HTMLElement, doc: Document): void {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const tabLink = target.closest<HTMLElement>("[data-tab-link]");
  if (tabLink) {
    event.preventDefault();
    showTab(root, tabLink.dataset["tabLink"] ?? "");
    return;
  }
  const stepLink = target.closest<HTMLElement>("[data-step-link]");
  const back = target.closest("[data-step-prev]");
  const forward = target.closest("[data-step-next]");
  let name: string | null = null;
  if (stepLink) {
    name = stepLink.dataset["stepLink"] ?? null;
  } else if (back || forward) {
    name = neighbour(stepNames(root), currentStep(root), back ? -1 : 1);
  }
  if (name === null) {
    return;
  }
  event.preventDefault();
  showStep(root, name);
  doc.defaultView?.history.replaceState(null, "", `#step-${name}`);
  // Back to the top of the steps when the last one was scrolled down.
  const nav = root.querySelector("nav");
  if (nav && nav.getBoundingClientRect().top < 0) {
    nav.scrollIntoView();
  }
}

/**
 * Wires the steps of the builder on the page, if there is one.
 *
 * @param doc - The document to look in. Defaults to the current page.
 */
export function initBuilderSteps(doc: Document = document): void {
  const root = doc.querySelector<HTMLElement>(`[${STEPS_ATTRIBUTE}]`);
  if (!root) {
    return;
  }
  root.addEventListener("click", (event) => handleClick(event, root, doc));
  // A field the browser refuses must be visible, or it cannot say why. The
  // browser reports the first refused field, so stay on that one's step.
  let revealed = false;
  root.addEventListener(
    "invalid",
    (event) => {
      if (!revealed && event.target instanceof Element) {
        revealed = true;
        reveal(root, event.target);
        setTimeout(() => {
          revealed = false;
        }, 0);
      }
    },
    true,
  );
  const wanted = doc.defaultView?.location.hash.replace(/^#step-/, "") ?? "";
  showStep(root, stepNames(root).includes(wanted) ? wanted : currentStep(root));
}
