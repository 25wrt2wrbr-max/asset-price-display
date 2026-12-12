"use strict";

/* ---- save the chart as a picture ----
   One button turns the drawn chart into a PNG card: name, badge, newest
   price and its day on top, the chart below. Price lines, alarms and the
   hover marks are left out, so the picture shows no positions or plans.
   Saved to the downloads folder, and copied to the clipboard where the
   browser allows it. */

const SHARE_DROP = [".alarm-line", ".price-line", ".mark-tag:not(.mark-flip)",
  ".crosshair", ".hover-dot", ".measure-line"];

/* Words for the card. Pure, so tests can read it. */
function shareCardText(data, badgeText, fmt) {
  if (!data || !data.symbol) return null;
  const pts = data.points || [];
  const last = pts.length ? pts[pts.length - 1] : null;
  let day = "";
  if (last && Number.isFinite(last.t)) {
    day = typeof sessionDay === "function"
      ? sessionDay(last.t, data.timezone || "UTC")
      : new Date(last.t * 1000).toISOString().slice(0, 10);
  }
  const safe = String(data.symbol).replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "chart";
  const name = data.name && data.name !== data.symbol ? data.name + " (" + data.symbol + ")" : String(data.symbol);
  return {
    title: name,
    badge: String(badgeText || "").trim(),
    price: last && Number.isFinite(last.c) ? fmt(last.c) + (day ? "  ·  " + day : "") : "",
    foot: "3-month daily chart. The label describes the chart; it is not a forecast.",
    filename: safe + "-" + (day || "chart") + ".png",
  };
}

/* Copy the drawn styles onto a clone, since a picture made from SVG text
   carries no stylesheet. Walks both trees in step, then drops the private marks. */
function shareSvgClone(svg) {
  const clone = svg.cloneNode(true);
  const src = [svg, ...svg.querySelectorAll("*")];
  const dst = [clone, ...clone.querySelectorAll("*")];
  const keys = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-opacity",
    "stroke-linecap", "opacity", "font-size", "font-family", "font-weight", "display", "visibility"];
  src.forEach((node, i) => {
    const cs = getComputedStyle(node);
    const out = dst[i];
    if (!out || !out.style) return;
    for (const k of keys) out.style.setProperty(k, cs.getPropertyValue(k));
  });
  for (const sel of SHARE_DROP) clone.querySelectorAll(sel).forEach((n) => n.remove());
  // The chart's own drawing size (its viewBox), so the picture is the same
  // whatever width the page gave it.
  const vb = String(svg.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number);
  const box = svg.getBoundingClientRect();
  const w = Math.round(vb[2] > 0 ? vb[2] : box.width);
  const h = Math.round(vb[3] > 0 ? vb[3] : box.height);
  clone.setAttribute("width", w);
  clone.setAttribute("height", h);
  return { clone, w, h };
}

/* The SVG namespace once on the root: some serializers write it, some do not,
   and a second copy makes the picture fail to load. Pure, for tests. */
function shareSvgText(text) {
  const open = text.match(/^<svg\b[^>]*>/);
  if (!open) return text;
  const tag = open[0];
  const count = (tag.match(/\sxmlns="/g) || []).length;
  if (count === 1) return text;
  let fixed = tag;
  if (count > 1) {
    let seen = false;
    fixed = tag.replace(/\sxmlns="[^"]*"/g, (m) => (seen ? "" : (seen = true, m)));
  } else {
    fixed = tag.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
  }
  return fixed + text.slice(tag.length);
}

function loadSvgImage(clone) {
  const text = shareSvgText(new XMLSerializer().serializeToString(clone));
  const url = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("chart picture did not draw"));
    img.src = url;
  });
}

/* PNG from a canvas; toDataURL where an engine has no toBlob. */
async function canvasPng(canvas) {
  if (typeof canvas.toBlob === "function") return new Promise((res) => canvas.toBlob(res, "image/png"));
  const url = canvas.toDataURL("image/png");
  const bin = atob(url.slice(url.indexOf(",") + 1));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: "image/png" });
}

async function makeShareCard() {
  const d = typeof state !== "undefined" ? state.data : null;
  const svg = document.querySelector("#plot svg");
  const badgeEl = document.getElementById("trendBadge");
  const text = shareCardText(d, badgeEl && !badgeEl.hidden ? document.getElementById("trendLabel").textContent : "",
    (p) => formatPrice(p, d));
  if (!text || !svg) throw new Error("no chart on screen");
  const { clone, w, h } = shareSvgClone(svg);
  const img = await loadSvgImage(clone);
  const scale = 2, pad = 20, head = 78, foot = 30;
  const canvas = document.createElement("canvas");
  canvas.width = (w + pad * 2) * scale;
  canvas.height = (h + head + foot) * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const page = getComputedStyle(document.body);
  ctx.fillStyle = page.backgroundColor && page.backgroundColor !== "rgba(0, 0, 0, 0)" ? page.backgroundColor : "#ffffff";
  ctx.fillRect(0, 0, w + pad * 2, h + head + foot);
  const ink = page.color || "#111111";
  const font = page.fontFamily || "system-ui, sans-serif";
  ctx.fillStyle = ink;
  ctx.font = "600 20px " + font;
  ctx.fillText(text.title, pad, 32);
  ctx.font = "15px " + font;
  ctx.fillText(text.price, pad, 58);
  if (text.badge) {
    const bs = getComputedStyle(badgeEl);
    ctx.font = "600 14px " + font;
    const bw = ctx.measureText(text.badge).width + 24;
    const bx = w + pad - bw;
    ctx.fillStyle = bs.backgroundColor && bs.backgroundColor !== "rgba(0, 0, 0, 0)" ? bs.backgroundColor : "#eeeeee";
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(bx, 16, bw, 28, 14); else ctx.rect(bx, 16, bw, 28);
    ctx.fill();
    ctx.fillStyle = bs.color || ink;
    ctx.fillText(text.badge, bx + 12, 35);
  }
  ctx.drawImage(img, pad, head, w, h);
  ctx.fillStyle = ink;
  ctx.globalAlpha = 0.65;
  ctx.font = "12px " + font;
  ctx.fillText(text.foot, pad, head + h + 20);
  ctx.globalAlpha = 1;
  const blob = await canvasPng(canvas);
  if (!blob) throw new Error("picture could not be made");
  return { blob, filename: text.filename };
}

async function saveShareCard() {
  const say = (t, busy) => { if (typeof chartNotice === "function") chartNotice(t, { busy: !!busy }); };
  say("Making the picture…", true);
  try {
    const { blob, filename } = await makeShareCard();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    let copied = false;
    try {
      if (navigator.clipboard && typeof ClipboardItem !== "undefined") {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        copied = true;
      }
    } catch { /* clipboard refused: the download still worked */ }
    say("Picture saved as " + filename + (copied ? " and copied, ready to paste." : ". Price lines and alarms are left out."));
    shareCardTimer = setTimeout(() => say(""), 6000);
  } catch (err) {
    say("Could not make the picture: " + (err && err.message ? err.message : "unknown error") + ".");
  }
}

/* ---- send the picture to another app ----
   The system share menu (Messages, Mail, Viber and so on), where the browser
   can hand it a file. Elsewhere the button stays hidden. */
function canShareFiles(nav, FileCtor) {
  try {
    if (!nav || typeof nav.share !== "function" || typeof nav.canShare !== "function") return false;
    return nav.canShare({ files: [new FileCtor(["x"], "chart.png", { type: "image/png" })] });
  } catch { return false; }
}

/* A picture the browser refused to share because drawing it took too long
   after the click. The next click on the same chart sends it at once. */
let shareHeld = null;

async function sendShareCard() {
  const say = (t, busy) => { if (typeof chartNotice === "function") chartNotice(t, { busy: !!busy }); };
  const symbol = typeof state !== "undefined" && state.data ? state.data.symbol : "";
  const held = shareHeld && shareHeld.symbol === symbol && Date.now() - shareHeld.at < 30000 ? shareHeld.card : null;
  shareHeld = null;
  let card = held;
  try {
    if (!card) {
      say("Making the picture…", true);
      card = await makeShareCard();
    }
    const file = new File([card.blob], card.filename, { type: "image/png" });
    await navigator.share({ files: [file] });
    say("Picture handed to the share menu.");
  } catch (err) {
    if (err && err.name === "AbortError") { say(""); return; }
    if (err && err.name === "NotAllowedError" && card && !held) {
      shareHeld = { symbol, at: Date.now(), card };
      say("Picture ready. Press Share once more to send it.");
      return;
    }
    say("Could not share the picture: " + (err && err.message ? err.message : "unknown error") +
      ". Use Save picture instead.");
  }
  shareCardTimer = setTimeout(() => say(""), 6000);
}

let shareCardTimer = 0;

function drawShareCardButton() {
  const b = document.getElementById("shareCardBtn");
  if (!b) return;
  const d = typeof state !== "undefined" ? state.data : null;
  b.hidden = !(d && d.points && d.points.length > 1);
  const send = document.getElementById("shareSheetBtn");
  if (send) send.hidden = b.hidden || !canShareFiles(typeof navigator !== "undefined" ? navigator : null,
    typeof File !== "undefined" ? File : null);
}

function bindShareCard() {
  const b = document.getElementById("shareCardBtn");
  if (!b || b.dataset.bound) return;
  b.dataset.bound = "1";
  b.addEventListener("click", () => { clearTimeout(shareCardTimer); saveShareCard(); });
  const send = document.getElementById("shareSheetBtn");
  if (send) send.addEventListener("click", () => { clearTimeout(shareCardTimer); sendShareCard(); });
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bindShareCard);
  else bindShareCard();
}

if (typeof module !== "undefined") {
  module.exports = { shareCardText, shareSvgText, canShareFiles, SHARE_DROP };
}
