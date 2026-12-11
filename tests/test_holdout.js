"use strict";
// Holdout pill: countdown, due, pass and fail.
const assert = require("node:assert/strict");
const { holdoutPill, addHoldoutPill } = require("../static/holdout.js");
assert.equal(holdoutPill(null), null);
let p = holdoutPill({ state: "waiting", daysLeft: 19, due: "2026-12-30", since: "2026-10-30" });
assert.equal(p.parts.map((x) => x.text).join(" "), "🧪 Holdout check in 19 days");
assert.match(p.title, /^A planned check-up of the trend labels\./);
assert.match(p.title, /tuned on prices up to 2026-10-30/);
assert.match(p.title, /runs on 2026-12-30, 19 days from now\.$/);
assert.match(p.title, /does not predict prices/);
assert.equal(holdoutPill({ state: "waiting", daysLeft: 1, due: "d", since: "s" }).parts[1].text, "in 1 day");
p = holdoutPill({ state: "due", due: "2026-12-30", since: "2026-10-30", noNewBars: true });
assert.equal(p.tone, "warn");
assert.match(p.title, /no new prices yet/);
const base = { labelled: 0.06, changes_per_100: 0.9 };
p = holdoutPill({ state: "pass", labelled: 0.071, changesPer100: 1.05, labelledOk: true, changesOk: true, baseline: base });
assert.equal(p.tone, "up");
assert.equal(p.parts[1].text, "✓ held");
assert.match(p.title, /labelled 7.1% of windows \(tuned 6.0%\); 1.05 label changes/);
p = holdoutPill({ state: "fail", labelled: 0.12, changesPer100: 0.9, labelledOk: false, changesOk: true, baseline: base });
assert.equal(p.parts[1].text, "✗ drifted");
assert.match(p.title, /\(tuned 6.0%\), too far;/);
// addHoldoutPill without a state leaves the row alone.
const row = [{ kind: "pse" }];
assert.equal(addHoldoutPill(row).length, 1);
console.log("test_holdout ok");
