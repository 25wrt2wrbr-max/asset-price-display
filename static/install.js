"use strict";

/* Install as an app (2026-12-11). The page already has a manifest and icons;
   this adds the button. Chrome and Edge hand over an install prompt
   (beforeinstallprompt), and the button opens it. Safari has no prompt, so
   the button says where its own menu item is. Hidden once the page runs as
   an installed app. Nothing is cached for offline use: every chart still
   comes fresh from the server (never an old chart). */

let installPrompt = null;
let installDone = false;          // installed in this session: hide for good

/* What the button should do here: "prompt", "safari", or null (hide). */
function installMode({ standalone, hasPrompt, isSafari, isIos, isChromium, done }) {
  if (standalone || done) return null;
  if (hasPrompt) return "prompt";
  if (isSafari || isIos) return "safari";
  if (isChromium) return "menu";
  return null;
}

function installHelp(mode, isIos) {
  if (mode === "menu") return "To install: in the browser menu (⋮ or …), choose the item to install this page as an app. " +
    "If it says Open in Asset Trends, it is already installed.";
  return isIos
    ? "To install: tap Share, then Add to Home Screen."
    : "To install: in Safari's menu bar choose File › Add to Dock.";
}

function installEnv() {
  const ua = navigator.userAgent || "";
  const standalone = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
    || navigator.standalone === true;
  const isIos = /iPhone|iPad|iPod/.test(ua);
  const isSafari = /Safari\//.test(ua) && !/Chrome\/|Chromium\/|Edg\/|OPR\//.test(ua) && /Apple/.test(navigator.vendor || "");
  const isChromium = /Chrome\/|Chromium\/|Edg\//.test(ua) && !/OPR\//.test(ua);
  return { standalone, hasPrompt: Boolean(installPrompt), isSafari, isIos, isChromium, done: installDone };
}

/* Feedback beside the button, kept 15 s: the chart's status line is
   rewritten on every refresh, so it is not used. */
function installSay(btn, text) {
  const note = document.getElementById("installNote");
  if (note) {
    note.textContent = text;
    note.hidden = false;
    clearTimeout(installSay.timer);
    installSay.timer = setTimeout(() => { note.hidden = true; note.textContent = ""; }, 15000);
  }
  btn.title = text;
}

function drawInstallButton() {
  const btn = document.getElementById("installApp");
  if (!btn) return;
  const env = installEnv();
  const mode = installMode(env);
  btn.hidden = !mode;
  btn.dataset.mode = mode || "";
  btn.title = mode === "prompt" ? "Open this page as its own app window, with its icon in the Dock."
    : mode ? installHelp(mode, env.isIos) : "";
}

function wireInstallButton() {
  const btn = document.getElementById("installApp");
  if (!btn || btn.dataset.bound) return;
  btn.dataset.bound = "1";
  btn.addEventListener("click", async () => {
    if (btn.dataset.mode === "prompt" && installPrompt) {
      const ask = installPrompt;
      installPrompt = null;
      try {
        await ask.prompt();
        const choice = await ask.userChoice;
        if (choice && choice.outcome === "accepted") installDone = true;
        installSay(btn, choice && choice.outcome === "accepted"
          ? "Installed. Open Asset Trends from the Dock or Launchpad."
          : "Not installed. The button stays here if you change your mind.");
      } catch {
        installSay(btn, "The browser did not open its install window. Try its menu: Install Asset Trends.");
      }
      drawInstallButton();
      return;
    }
    const env = installEnv();
    installSay(btn, installHelp(installMode(env), env.isIos));
  });
}

// The desk and movers start hidden until their data arrives.
function revealAppShortcut() {
  const id = location.hash.slice(1);
  if (!["watchHeading", "morningDesk", "moversBox"].includes(id)) return;
  const target = document.getElementById(id);
  if (!target) return;
  if (!target.hidden) {
    target.scrollIntoView({block: "start"});
    return;
  }
  if (id === "moversBox") document.getElementById("watchHeading")?.scrollIntoView({block: "start"});
  const observer = new MutationObserver(() => {
    if (target.hidden) return;
    stop();
    if (location.hash === "#" + id) target.scrollIntoView({block: "start"});
  });
  const cancelEvents = ["pointerdown", "wheel", "keydown", "hashchange"];
  const timer = setTimeout(stop, 30000);
  function stop() {
    clearTimeout(timer);
    observer.disconnect();
    for (const name of cancelEvents) window.removeEventListener(name, stop);
  }
  for (const name of cancelEvents) window.addEventListener(name, stop, {once: true});
  observer.observe(target, {attributes: true, attributeFilter: ["hidden"]});
}

if (typeof window !== "undefined" && typeof module === "undefined") {
  window.addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();          // the button opens it, not the browser bar
    installPrompt = ev;
    drawInstallButton();
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    installDone = true;
    const btn = document.getElementById("installApp");
    if (btn) btn.hidden = true;
    if (btn) installSay(btn, "Installed. Open Asset Trends from the Dock or Launchpad.");
  });
  // The helper Chrome needs before it offers to install (static/sw.js).
  if (navigator.serviceWorker && window.isSecureContext) {
    navigator.serviceWorker.register("/static/sw.js", { scope: "/" }).catch(() => {});
  }
  const boot = () => { wireInstallButton(); drawInstallButton(); revealAppShortcut(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
}

if (typeof module !== "undefined") module.exports = { installMode, installHelp, revealAppShortcut };
