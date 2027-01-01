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

/* The three label points in Filipino, built from the same rows (levelRows). */
function wikaFlipChip(rows, data, fmt) {
  if (!rows || !rows.length) return null;
  const what = data.yieldSeries ? "yield" : "presyo";
  const pills = rows.map((r) => {
    const word = WIKA_WORD[r.name];
    if (r.now) return { name: r.name, now: true, text: word + " ngayon", hover: "Ang label ng tsart ngayon ay " + word + "." };
    if (r.price === null) return { name: r.name, now: false, text: word + ": walang tiyak na " + what,
      hover: "Wala pang iisang " + what + " na gagawing " + word + " ang tsart. Depende ito sa galaw ng mga susunod na araw." };
    const past = r.side === "down" ? "o mas mababa" : "o mas mataas";
    const pct = (r.pct >= 0 ? "+" : "−") + Math.abs(r.pct).toFixed(1) + "%";
    if (r.days) return { name: r.name, now: false,
      text: word + ": mga " + fmt(r.price) + " " + past + ", sa loob ng ~" + r.days + " araw (" + pct + ")",
      hover: "Walang iisang araw na gagawing " + word + " ang tsart. Kailangan ng tuloy-tuloy na galaw hanggang mga " +
        fmt(r.price) + " sa loob ng mga " + r.days + " araw ng kalakalan. Tantiya lang ito, hindi hula." };
    return { name: r.name, now: false,
      text: word + ": " + fmt(r.price) + " " + past + (r.closes > 1 ? " nang " + r.closes + " araw" : "") + " (" + pct + ")",
      hover: "Magiging " + word + " ang label kapag nagsara " + (r.closes > 1 ? "nang " + r.closes + " sunod na araw " : "") +
        "sa mga " + fmt(r.price) + " " + past + ". Puwedeng gumalaw ang antas na ito araw-araw. Hindi ito hula." };
  });
  return { pills, text: pills.map((p) => p.text).join(" · ") };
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
  wikaWrap("flipChipParts", (r, args) => (r ? wikaFlipChip(levelRows(args[0]), args[0], args[1]) : r));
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
