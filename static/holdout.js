"use strict";

/* Holdout check pill (2026-12-11): where the long-term test of the trend
   check stands (holdout.py, docs/long-term-test.md). A countdown before the
   due day, "due" after it, then a pass or fail pill once a result is on disk.
   Read at page load, hourly and when the tab returns; it joins the overview pills. */

const HOLDOUT_EVERY = 3600e3;      // hourly, and when the tab comes back
let holdoutState = null;

/* The plain-words story every holdout pill starts its hover with. */
function holdoutWhy(s) {
  return "A planned check-up of the trend labels. The rules behind bullish, bearish and neutral were tuned on prices up to " +
    s.since + ". Later prices were kept out on purpose, so they make a fair test. The check runs the same rules on those new prices and asks two things: " +
    "do about 6% of charts still carry a bullish or bearish label, and do labels still change about as rarely (around once per 100 trading days)? " +
    "About the same means the rules work as designed. Very different means they were fitted too closely to the past. " +
    "It does not predict prices.";
}

function holdoutPill(s) {
  if (!s || !s.state) return null;
  const pct = (x) => (x * 100).toFixed(1) + "%";
  if (s.state === "waiting") {
    const d = s.daysLeft;
    return { kind: "holdout", parts: [{ text: "🧪 Holdout check" }, { text: "in " + d + " day" + (d === 1 ? "" : "s"), tone: "muted" }],
      title: holdoutWhy(s) + " The check runs on " + s.due + ", " + d + " day" + (d === 1 ? "" : "s") + " from now." };
  }
  if (s.state === "due") {
    return { kind: "holdout", tone: "warn", parts: [{ text: "🧪 Holdout check due" }],
      title: holdoutWhy(s) + " It has been due since " + s.due + " and has not been run yet." +
        (s.noNewBars ? " The last try found no new prices yet." : "") +
        " To run it: refresh the price history, then run lab/holdout_stability.py --since " + s.since + " (steps in docs/long-term-test.md)." };
  }
  if (s.state === "pass" || s.state === "fail") {
    const b = s.baseline || {};
    const pass = s.state === "pass";
    return { kind: "holdout", tone: pass ? "up" : "down",
      parts: [{ text: "🧪 Holdout" }, { text: pass ? "✓ held" : "✗ drifted", tone: pass ? "up" : "down" }],
      title: holdoutWhy(s) + " Result on the new prices: labelled " + pct(s.labelled) + " of windows (tuned " + pct(b.labelled) + ")" +
        (s.labelledOk ? "" : ", too far") + "; " + s.changesPer100 + " label changes per 100 bars (tuned " +
        b.changes_per_100 + ")" + (s.changesOk ? "" : ", too far") + "." +
        (pass ? " The trend check behaves as it did when tuned." : " Log it in docs/variants-tried.md and rethink.") };
  }
  return null;
}

function addHoldoutPill(pills) {
  const p = holdoutPill(holdoutState);
  if (p && Array.isArray(pills) && !pills.some((x) => x.kind === "holdout")) pills.push(p);
  return pills;
}

/* Put the pill into rows already drawn, so it shows without waiting for the
   next digest. */
function showHoldoutPillNow() {
  const p = holdoutPill(holdoutState);
  for (const box of document.querySelectorAll(".glance-pills")) {
    const old = box.querySelector(".kind-holdout");
    if (old) old.remove();
    if (p && typeof drawGlancePills === "function") {
      const tmp = document.createElement("span");
      drawGlancePills(tmp, [p]);
      box.append(...tmp.childNodes);
    }
  }
}

async function loadHoldout() {
  try {
    const s = await requestJSON("/api/holdout");
    holdoutState = s && s.ok ? s : null;
  } catch { /* keep the last answer */ }
  showHoldoutPillNow();
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  setTimeout(loadHoldout, 1500);
  setInterval(loadHoldout, HOLDOUT_EVERY);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) loadHoldout(); });
}

if (typeof module !== "undefined") module.exports = { holdoutPill, addHoldoutPill };
