"use strict";

/* ---- Filipino words (one switch, saved in this browser) ----
   Changes only the words shown: the badge, the direction cells, the
   watchlist tags, the flip chip and bells and the stop pills. Labels, scores
   and every number stay as the server sent them. English is the default. */
const WIKA_KEY = "apd-lang";

const WIKA_WORD = { bullish: "Pataas", bearish: "Pababa", neutral: "Patag" };

/* Short phrases, longest first so "leaning bullish" wins over "bullish". */
const WIKA_PHRASES = [
  ["yield at 3-month high", "yield, pinakamataas sa 3 buwan"],
  ["yield at 3-month low", "yield, pinakamababa sa 3 buwan"],
  ["at 3-month high", "pinakamataas sa 3 buwan"],
  ["at 3-month low", "pinakamababa sa 3 buwan"],
  ["leaning bullish", "nakahilig pataas"],
  ["leaning bearish", "nakahilig pababa"],
  ["pulling back", "umaatras"],
  ["bouncing", "bumabawi"],
  ["yield rising", "tumataas ang yield"],
  ["yield falling", "bumababa ang yield"],
  ["yield flat", "patag ang yield"],
  ["no clear trend", "walang malinaw na takbo"],
  ["strength: strong", "lakas: malakas"],
  ["strength: medium", "lakas: katamtaman"],
  ["strength: holding", "lakas: kumakapit"],
  ["Bullish", "Pataas"],
  ["Bearish", "Pababa"],
  ["Neutral", "Patag"],
];

function wikaOn() {
  try { return localStorage.getItem(WIKA_KEY) === "fil"; } catch { return false; }
}

/* English phrase(s) to Filipino. Whole phrases only; anything unknown stays. */
function wika(text) {
  let s = String(text == null ? "" : text);
  for (const [en, fil] of WIKA_PHRASES) {
    s = s.replace(new RegExp("(^|[^A-Za-z])" + en.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?![A-Za-z])", "g"),
      (m, pre) => pre + fil);
  }
  return s.replace(/volume (\d+(?:\.\d+)?)× usual/g, "volume $1× ng karaniwan");
}

/* Flip chip in Filipino, built from the same server field. */
function wikaFlipChip(data, fmt) {
  const f = data && data.flip;
  const now = data && data.trend && data.trend.label;
  const pts = data && data.points;
  const last = pts && pts.length ? pts[pts.length - 1].c : null;
  if (!f || !WIKA_WORD[now] || !(last > 0)) return null;
  const what = data.yieldSeries ? "yield" : "presyo";
  const parts = [], hovers = [];
  for (const side of ["down", "up"]) {
    const e = f[side];
    if (!e || !Number.isFinite(e.price) || !WIKA_WORD[e.to]) continue;
    const pct = (e.price / last - 1) * 100;
    parts.push((side === "down" ? "↓ " : "↑ ") + WIKA_WORD[e.to] + " sa " + fmt(e.price) +
      " (" + (pct >= 0 ? "+" : "−") + Math.abs(pct).toFixed(1) + "%)");
    hovers.push("Kung ang pinakabagong " + what + " ay " + fmt(e.price) + (side === "down" ? " o mas mababa" : " o mas mataas") +
      ", magiging " + WIKA_WORD[e.to] + " ang label (ngayon " + WIKA_WORD[now] + ").");
  }
  return parts.length
    ? { text: "Pihitan: " + parts.join(" · "), hover: hovers.join(" ") + " Parehong sukat ng badge. Hindi ito hula." }
    : { text: "Pihitan: wala mula kalahati hanggang doble ng " + what,
        hover: "Walang " + what + " mula kalahati hanggang doble ng ngayon ang magpapabago sa label na " +
          WIKA_WORD[now] + ". Hindi ito hula." };
}

function wikaWrap(name, after) {
  const orig = typeof globalThis[name] === "function" ? globalThis[name] : null;
  if (!orig || orig._wika) return;
  const wrapped = function (...args) {
    const out = orig.apply(this, args);
    return wikaOn() ? after(out, args) : out;
  };
  wrapped._wika = true;
  wrapped._wikaOrig = orig;
  globalThis[name] = wrapped;
}

function wikaInstall() {
  wikaWrap("badgePhrase", (s) => wika(s));
  wikaWrap("extremePhrase", (s) => wika(s));
  wikaWrap("volumePhrase", (s) => wika(s));
  wikaWrap("rowDirectionPhrase", (r) => r && { ...r, text: wika(r.text), pull: wika(r.pull) });
  wikaWrap("watchTagPhrase", (r) => r && { ...r, text: wika(r.text) });
  wikaWrap("flipChipParts", (r, args) => (r ? wikaFlipChip(args[0], args[1]) : r));
  wikaWrap("flipBellSpecs", (list) => (list || []).map((s) => ({
    ...s,
    title: s.already
      ? "May alarm na sa antas na ito. Alisin ito sa listahan ng alarm sa ilalim ng tsart."
      : "Tutunog kapag nagsara ang araw " + (s.side === "down" ? "sa o mas mababa sa" : "sa o mas mataas sa") +
        " antas ng pihitan. Gumagalaw ang pihitan araw-araw; hindi gumagalaw ang alarm. Hindi ito hula.",
  })));
  wikaWrap("stopPillParts", (r) => {
    if (!r) return r;
    if (r.note) return { note: /above zero/.test(r.note) ? "Ang stop ay dapat presyong higit sa zero." : "Ang stop ay hindi mas mababa sa presyo ngayon, kaya walang talong napipigilan." };
    return { ...r, pills: r.pills.map((p) => ({ ...p, text: p.text.replace(/ sh$/, " shares") })) };
  });
  wikaWrap("drawTrend", (out) => {
    const sc = document.getElementById("trendScore");
    if (sc) sc.textContent = wika(sc.textContent);
    return out;
  });
}

function drawLangToggle() {
  const b = document.getElementById("langToggle");
  if (!b) return;
  const on = wikaOn();
  b.textContent = on ? "English" : "Filipino";
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.title = on ? "Ibalik sa English ang mga salita" : "Show the badges and pills in Filipino";
}

function bindLangToggle() {
  const b = document.getElementById("langToggle");
  if (!b || b.dataset.bound) return;
  b.dataset.bound = "1";
  drawLangToggle();
  const lead = document.querySelector(".stop-pill-lead");
  if (lead && wikaOn()) lead.textContent = "Kapag tinamaan ang stop";
  b.addEventListener("click", () => {
    const next = wikaOn() ? "en" : "fil";
    try { localStorage.setItem(WIKA_KEY, next); } catch {}
    drawLangToggle();
    if (typeof chartNotice === "function") {
      chartNotice(next === "fil" ? "Lumilipat sa Filipino…" : "Switching to English…", { busy: true });
    }
    // Tables, watchlist and chart all redraw with the new words.
    setTimeout(() => location.reload(), 150);
  });
}

if (typeof globalThis !== "undefined" && typeof document !== "undefined") {
  wikaInstall();
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bindLangToggle);
  else bindLangToggle();
}

if (typeof module !== "undefined") {
  module.exports = { wika, wikaFlipChip, WIKA_PHRASES, WIKA_WORD };
}
