"use strict";
// Install button: the mode each browser gets.
const assert = require("node:assert/strict");
const { installMode, installHelp } = require("../static/install.js");
const fs = require("node:fs");
const path = require("node:path");
const html0 = () => fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert.equal(installMode({ standalone: true, hasPrompt: true }), null);       // already an app
assert.equal(installMode({ standalone: false, hasPrompt: true }), "prompt");  // Chrome, Edge
assert.equal(installMode({ standalone: false, hasPrompt: false, isSafari: true }), "safari");
assert.equal(installMode({ standalone: false, hasPrompt: false, isIos: true }), "safari");
assert.equal(installMode({ standalone: false, hasPrompt: false, isChromium: true }), "menu");
assert.equal(installMode({ standalone: false, hasPrompt: false }), null);     // Firefox: no way in
assert.equal(installMode({ standalone: false, isChromium: true, done: true }), null);  // just installed
assert.match(html0(), /id="installNote"[^>]*role="status"/);
assert.match(installHelp("safari", false), /File › Add to Dock/);
assert.match(installHelp("safari", true), /Add to Home Screen/);
assert.match(installHelp("menu", false), /already installed/);
// The helper never stores anything and only answers page loads.
const sw = fs.readFileSync(path.join(__dirname, "../static/sw.js"), "utf8");
assert.doesNotMatch(sw, /caches\./);
assert.match(sw, /req\.mode !== "navigate"/);
const html = fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert.match(html, /id="installApp"[^>]*hidden/);
assert.match(html, /rel="manifest"/);
const man = JSON.parse(fs.readFileSync(path.join(__dirname, "../static/manifest.webmanifest"), "utf8"));
assert.equal(man.display, "standalone");
for (const icon of man.icons) assert.ok(fs.existsSync(path.join(__dirname, "..", icon.src)), icon.src);
console.log("test_install ok");

assert.deepEqual(man.shortcuts.map((s) => s.name), ["Watchlist", "Desk", "Movers"]);
for (const link of man.shortcuts) {
  assert.ok(link.url.startsWith("/#"));
  assert.ok(html.includes('id="' + link.url.slice(2) + '"'));
}
const { revealAppShortcut } = require("../static/install.js");
const visits = [];
let reveal;
global.window = {addEventListener() {}, removeEventListener() {}};
global.MutationObserver = class {
  constructor(fn) { reveal = fn; }
  observe() {}
  disconnect() {}
};
const moverBox = {hidden: true, scrollIntoView() {visits.push("movers");}};
global.location = {hash: "#moversBox"};
global.document = {getElementById: (id) => id === "moversBox" ? moverBox :
  {scrollIntoView() {visits.push("watch");}}};
revealAppShortcut();
assert.deepEqual(visits, ["watch"]);
moverBox.hidden = false;
reveal();
assert.deepEqual(visits, ["watch", "movers"]);
