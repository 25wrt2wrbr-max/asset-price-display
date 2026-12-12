const assert = require("node:assert/strict");
const { rollBars, rollReads } = require("../static/rollticks.js");
global.sessionDay = require("../static/peso.js").sessionDay;
rollReads.set("ZN=F", { marks: [{ day: "2026-09-21" }] });
const points = ["2026-09-18","2026-09-21"].map((day) => ({ t: Date.parse(day+"T17:00:00Z")/1000 }));
assert.deepEqual(rollBars("ZN=F", points), [1]);
assert.deepEqual(rollBars("ZB=F", points), []);
