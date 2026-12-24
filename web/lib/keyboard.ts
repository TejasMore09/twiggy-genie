/**
 * Is the keyboard of a phone open? No browser says so directly. It is open while someone types
 * and much of the height is missing. Android makes the page shorter, and an iPhone only makes the
 * visible part smaller, so both are compared with the largest height seen.
 */
const KEYBOARD_PX = 150;

/** These open no keyboard. */
const TAPPED = ["button", "checkbox", "file", "radio", "range", "reset", "submit"];

function takesText(element: Element | null): boolean {
  if (element instanceof HTMLInputElement) return !TAPPED.includes(element.type);
  return element instanceof HTMLTextAreaElement;
}

/**
 * Sets `data-keyboard` on <html>, which hides the bottom tab bar, and `--covered`: how much of the
 * page the keyboard covers, so that the message field stays above it. See globals.css.
 */
export function watchKeyboard(): () => void {
  const visible = window.visualViewport;
  if (!visible) return () => {};
  const root = document.documentElement;
  let width = 0;
  let tallest = 0;
  const look = () => {
    // Zooming in makes the visible part smaller too, but nothing is covered then.
    const height = visible.height * visible.scale;
    if (window.innerWidth !== width) {
      width = window.innerWidth;
      tallest = 0;
    }
    tallest = Math.max(tallest, height);
    const isOpen = takesText(document.activeElement) && tallest - height > KEYBOARD_PX;
    root.toggleAttribute("data-keyboard", isOpen);
    const covered = isOpen ? root.clientHeight - visible.height - visible.offsetTop : 0;
    root.style.setProperty("--covered", `${Math.max(0, Math.round(covered))}px`);
  };
  look();
  const page = new AbortController();
  const options = { signal: page.signal };
  visible.addEventListener("resize", look, options);
  visible.addEventListener("scroll", look, options);
  document.addEventListener("focusin", look, options);
  // The next element has the focus only after this event.
  document.addEventListener("focusout", () => setTimeout(look), options);
  return () => page.abort();
}
