"use strict";
// Label strip runs and wording.
const assert = require("assert");
const path = require("path");
const { labelRuns, labelStripSentence } = require(path.join(__dirname, "..", "static", "labelstrip.js"));

assert.deepStrictEqual(labelRuns([null, "neutral", "neutral", "bullish"]), [
  { label: null, from: 0, to: 0 }, { label: "neutral", from: 1, to: 2 }, { label: "bullish", from: 3, to: 3 },
]);
const line = labelStripSentence({ summary: { bars: 252, changes: 1,
  counts: { bullish: 18, bearish: 0, neutral: 234 }, longest: { bullish: 18, bearish: 0 } } });
assert.ok(line.startsWith("Past year: bullish on 18 of 252 bars (7%), bearish on 0 (0%), neutral on 234"), line);
assert.ok(line.includes("1 label change ·"), line);
assert.ok(!line.includes("bearish run"), line);
assert.ok(line.endsWith("What happened, not odds."), line);
assert.strictEqual(labelStripSentence({ summary: { bars: 0 } }), "");
// Staying power: whole runs only (first and current runs left out), median.
const { labelStaying, stayingPills } = require(path.join(__dirname, "..", "static", "labelstrip.js"));
const L = (s) => s.split("").map((c) => ({ u: "bullish", d: "bearish", n: "neutral", "-": null }[c]));
let st = labelStaying(L("--uuunnuuuuunnuunnddddnnuuuuuuuu"));
// runs: uuu(cut) nn uuuuu nn uu nn dddd nn uuuuuuuu(current)
assert.deepStrictEqual(st.current, { label: "bullish", bars: 8, cut: false });
assert.deepStrictEqual(st.typical.bullish, { median: 3.5, runs: 2, longest: 5 });
assert.deepStrictEqual(st.typical.bearish, { median: 4, runs: 1, longest: 4 });
let pills = stayingPills(st);
assert.strictEqual(pills.length, 2);
assert.strictEqual(pills[0].text, "Bullish 8 · typical 3.5");
assert.strictEqual(pills[0].ratio, 2);                 // capped at twice typical
assert.ok(pills[0].hover.startsWith("This bullish run is 8 bars long. Past bullish runs"), pills[0].hover);
assert.ok(pills[0].hover.endsWith("What happened, not odds."));
assert.strictEqual(pills[1].text, "Bearish · typical 4");
assert.strictEqual(pills[1].ratio, null);
// One run on screen the whole year: no typical, flagged as cut off.
st = labelStaying(L("uuuuu"));
assert.deepStrictEqual(st.current, { label: "bullish", bars: 5, cut: true });
pills = stayingPills(st);
assert.strictEqual(pills.length, 1);
assert.strictEqual(pills[0].text, "Bullish 5 · no past run");
assert.ok(pills[0].hover.includes("started before the strip"));
// Unlabelled bars are dropped before runs are cut, like the note's count.
st = labelStaying(L("uuunnuuuuu-uuunn-uuuu"));
assert.deepStrictEqual(st.current, { label: "bullish", bars: 4, cut: false });
assert.deepStrictEqual(st.typical.bullish, { median: 8, runs: 1, longest: 8 });
// An unscored newest bar: nothing is called current.
assert.strictEqual(labelStaying(L("uunnuun-")).current, null);
// Neutral now, no whole labelled runs: nothing to show.
assert.strictEqual(stayingPills(labelStaying(L("nnnnn"))).length, 0);
assert.strictEqual(stayingPills(labelStaying([])).length, 0);
console.log("label strip: ok");
{
  const fs = require("node:fs"), vm = require("node:vm");
  const box = vm.createContext({sessionDay:t=>new Date(t*1000).toISOString().slice(0,10)});
  vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/labelstrip.js"),"utf8"),box);
  const h = {t:[86400,172800],labels:["neutral","bullish"]};
  assert.equal(box.boughtRibbon(h,"1970-01-03").labels.join(),"bullish");
  assert.equal(box.boughtRibbon(h,"1970-01-01").partial,true);
  assert.equal(box.boughtRibbon(h,"1970-01-04"),null);
  assert.equal(box.boughtRibbon(h,null),null);
}
const hist = require("node:vm").createContext({sessionDay:require("../static/peso.js").sessionDay});
require("node:vm").runInContext(require("node:fs").readFileSync(path.join(__dirname,"../static/labelstrip.js"),"utf8"),hist);
const sample = {tuningEnd:"2026-10-30", t:[29,30,31].map(d => Date.UTC(2026,9,d,16)/1000), labels:L("nun")};
assert.equal(hist.firstUnseen(sample,0),2);
assert.equal(hist.firstUnseen({...sample, timezone:"Asia/Manila"},0),1);
assert.equal(hist.firstUnseen({...sample, tuningEnd:"2027-01-01"},0),-1);
assert.equal(hist.postTuningRate(L("nuudd"),1).rate,100/3);
assert.equal(hist.postTuningRate(L("nu-d"),2),null);
assert.equal(hist.postTuningRate(L("nuud"),-1),null);
assert.equal(hist.postTuningRate(L("nuud"),3),null);
assert.deepEqual(labelRuns(L("uuuu"),[false,true,true,false]).map(r=>r.to),[0,2,3]);
assert.equal(labelRuns(L("uuuu")).length,1);
