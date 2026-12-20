// The layout checks phone-check.mjs runs on every page (decision 138), shared
// with e2e-accounts.mjs (X2 part 2) so the accounts screens meet the same bar.
// `audit` runs inside the page (page.evaluate serializes it), so it may only
// use the browser's own globals.

/** Runs in the page. Returns { overflow, clipped: [...], small: [...] }. */
export function audit() {
  const root = document.documentElement;
  const vw = root.clientWidth;
  const shown = (el) => {
    for (let n = el; n; n = n.parentElement) {
      const s = getComputedStyle(n);
      if (s.display === "none" || s.visibility === "hidden" || n.hidden) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const scrollsOnPurpose = (el) => {
    for (let n = el.parentElement; n; n = n.parentElement) {
      if (n === document.body) return false;
      if (["auto", "scroll"].includes(getComputedStyle(n).overflowX)) return true;
    }
    return false;
  };
  const describe = (el) => {
    const text = (el.getAttribute("aria-label") || el.textContent || el.value || "").trim();
    return `${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ")[0] : ""}`
      + ` "${text.slice(0, 40)}"`;
  };
  // A link in running text: inline, and its parent has words besides it.
  const inSentence = (el) => el.tagName === "A" && getComputedStyle(el).display === "inline"
    && el.parentElement.textContent.trim().length > el.textContent.trim().length + 2;

  const clipped = [];
  for (const el of document.body.querySelectorAll("*")) {
    if (!shown(el) || el.closest(".confetti-overlay")) continue;
    const r = el.getBoundingClientRect();
    if (r.right > vw + 1 && !scrollsOnPurpose(el)) clipped.push(`${describe(el)} ends at ${Math.round(r.right)}px`);
  }
  // The tab bar may scroll inside itself as a safety net, but at these widths
  // every tab should fit: a hidden tab is easy to miss.
  for (const bar of document.querySelectorAll("[role=tablist]")) {
    if (shown(bar) && bar.scrollWidth > bar.clientWidth + 1) {
      clipped.push(`tab bar needs ${bar.scrollWidth}px but has ${bar.clientWidth}px`);
    }
  }

  const small = [];
  const targets = document.querySelectorAll(
    "a[href], button, input:not([type=hidden]), select, textarea, [role=tab], label.chip");
  for (let el of targets) {
    // A visually hidden checkbox inside a chip: the label is what you tap.
    if (el.tagName === "INPUT" && ["checkbox", "radio"].includes(el.type) && el.closest("label")) {
      el = el.closest("label");
    }
    if (el.tagName === "INPUT" && el.type === "file") continue;   // opened by its button
    if (!shown(el) || inSentence(el)) continue;
    // A link stretched over its row (::after, inset 0): the row is what you tap.
    const r = (el.matches(".row-link") ? el.closest(".line") : el).getBoundingClientRect();
    if (r.width < 43.5 || r.height < 43.5) {
      small.push(`${describe(el)} is ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
  }
  // Decision 143: every :hover rule sits inside @media (hover: hover).
  const hover = [];
  const walkRules = (rules, hoverable) => {
    for (const rule of rules) {
      if (rule instanceof CSSMediaRule) {
        walkRules(rule.cssRules, hoverable || /\(hover:\s*hover\)/.test(rule.conditionText));
      } else if (rule.selectorText?.includes(":hover") && !hoverable) {
        hover.push(rule.selectorText);
      }
    }
  };
  for (const sheet of document.styleSheets) walkRules(sheet.cssRules, false);
  return { overflow: root.scrollWidth - vw, clipped: [...new Set(clipped)], small: [...new Set(small)],
           hover };
}
