"use strict";
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const rows = { children: [], replaceChildren() { this.children = []; }, append(x) { this.children.push(x); } };
const summary = {};
const document = {
  createElement() { return { children: [], append(x) { this.children.push(x); } }; },
  getElementById(id) { return id === "statusRows" ? rows : summary; },
  addEventListener() {},
};
const ctx = { document, fetch: () => new Promise(() => {}), setInterval() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync("static/status.js", "utf8"), ctx);
ctx.draw({ now: 100, sources: [{ source: "feed", state: "failing", lastError: "offline", month: {checkedBars: 100, flaggedBars: 3} }] });
assert.equal(rows.children[0].children[7].textContent, "3 / 100");
assert.match(rows.children[0].children[7].title, /3\.00%/);
assert.equal(rows.children[1].children[0].colSpan, 10);
ctx.draw({ now: 100, sources: [{ source: "feed", state: "ok", month: {} }] });
assert.equal(rows.children[0].children[7].textContent, "—");
console.log("status quality display ok");
