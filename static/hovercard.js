"use strict";

/* Hover cards (2026-12-11) for the new features: the holdout pill, the
   staying-power pills and the move-together tiles. The browser's own title
   tooltip is slow, small and easy to miss (and absent on touch screens), so
   their sentence shows in a card at once: on mouse-over, on keyboard focus,
   or on a tap. Escape or moving away hides it. */

const HOVERCARD_SEL = ".glance-pill.kind-holdout, .glance-pill.kind-alarm, .glance-pill.kind-turns, .stay-pill, .together-tile, .together-head, .flip-chip";
let hovercardEl = null;
let hovercardFor = null;

function hovercardText(target) {
  if (target.title) {            // the card replaces the slow native tooltip
    target.dataset.hover = target.title;
    target.removeAttribute("title");
  }
  return target.dataset.hover || "";
}

function hovercardShow(target) {
  const text = hovercardText(target);
  if (!text) return;
  if (!hovercardEl) {
    hovercardEl = document.createElement("div");
    hovercardEl.className = "hovercard";
    hovercardEl.id = "hovercard";
    hovercardEl.setAttribute("role", "tooltip");
    document.body.append(hovercardEl);
  }
  hovercardEl.textContent = text;
  hovercardEl.hidden = false;
  hovercardFor = target;
  target.setAttribute("aria-describedby", "hovercard");
  const r = target.getBoundingClientRect();
  const w = Math.min(380, window.innerWidth - 16);
  hovercardEl.style.maxWidth = w + "px";
  const cw = hovercardEl.offsetWidth, ch = hovercardEl.offsetHeight;
  let left = r.left + r.width / 2 - cw / 2;
  left = Math.max(8, Math.min(window.innerWidth - cw - 8, left));
  let top = r.bottom + 8;
  if (top + ch > window.innerHeight - 8 && r.top - ch - 8 > 8) top = r.top - ch - 8;
  hovercardEl.style.left = (left + window.scrollX) + "px";
  hovercardEl.style.top = (top + window.scrollY) + "px";
}

function hovercardHide() {
  if (hovercardEl) hovercardEl.hidden = true;
  if (hovercardFor) hovercardFor.removeAttribute("aria-describedby");
  hovercardFor = null;
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pointerover", (ev) => {
    const t = ev.target.closest && ev.target.closest(HOVERCARD_SEL);
    if (t && t !== hovercardFor) hovercardShow(t);
    else if (!t && hovercardFor) hovercardHide();
  });
  document.addEventListener("focusin", (ev) => {
    const t = ev.target.closest && ev.target.closest(HOVERCARD_SEL);
    if (t) hovercardShow(t); else hovercardHide();
  });
  document.addEventListener("click", (ev) => {
    const t = ev.target.closest && ev.target.closest(HOVERCARD_SEL);
    if (t) { if (t === hovercardFor) hovercardHide(); else hovercardShow(t); }
    else if (hovercardFor) hovercardHide();
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hovercardHide(); });
  window.addEventListener("scroll", hovercardHide, { passive: true });
}

if (typeof module !== "undefined") module.exports = { HOVERCARD_SEL, hovercardText };
