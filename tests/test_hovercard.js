"use strict";
// Hover cards: the sentence moves off the slow native tooltip into the card.
const assert = require("node:assert/strict");
const { HOVERCARD_SEL, hovercardText } = require("../static/hovercard.js");
for (const s of [".kind-holdout", ".stay-pill", ".together-tile", ".together-head"]) assert.ok(HOVERCARD_SEL.includes(s), s);
const el = { title: "A planned check-up.", dataset: {}, removeAttribute(k) { if (k === "title") this.title = ""; } };
assert.equal(hovercardText(el), "A planned check-up.");
assert.equal(el.title, "");
assert.equal(hovercardText(el), "A planned check-up.");   // second time from the stored copy
const fs = require("node:fs"), path = require("node:path");
const html = fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert.match(html, /static\/hovercard\.js/);
console.log("test_hovercard ok");
