"use strict";
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const box = vm.createContext({});
for (const name of ["verdict", "chart"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static", name + ".js"), "utf8"), box);
}
assert.equal(box.closeExtremes([3, 1, 7, 7, 4]).map(x => x.i).join(), "3,1");
assert.equal(box.closeExtremes([2, 2]).length, 0);
assert.equal(box.closeExtremes([1]).length, 0);
const bars = [100, 80, 100].map(c => ({c}));
assert.equal(box.barMoves(bars, 1), "Day −20.00% · Since then +25.00%");
assert.equal(box.barMoves(bars, 0), "Since then +0.00%");
assert.equal(box.barMoves(bars, 2, true), "Day +20.000 pt");
assert.equal(box.barMoves([{c:0},{c:1}], 0), "");
const routine = Array.from({length: 16}, (_, i) => 100 + i);
assert.equal(box.unusualMoves(routine).size, 0);
assert.ok(box.unusualMoves([...routine, 90]).get(16) > 3);
assert.equal(box.unusualMoves([100, 10]).size, 0);
assert.equal(box.unusualMoves([...Array(15).fill(10), 12]).size, 0);
const coin = {type:"CRYPTOCURRENCY", points:[100,110,105,103].map((c,i) =>
  ({c, t:Date.UTC(2026,11,11+i)/1000}))};
const parts = box.coinContributions(coin);
assert.equal(parts.Weekends,5);
assert.equal(parts.Weekdays,-2);
assert.equal(box.coinContributions({...coin,type:"EQUITY"}), null);
assert.equal(box.coinContributions({...coin,points:coin.points.filter((p,i)=>i!==1)}), null);
assert.match(box.turnWords({onset:{evidence:{score:-0.4,drift:-2.4,entryScore:-0.25,entryDrift:-1.96}}}), /−?0.400 vs -0.25.*-2.40 vs -1.96/);

const shown = ["ABC", "DEF", "GHI"];
assert.equal(box.swipeTarget(shown, "abc", -80, 23, 210), "DEF");
assert.equal(box.swipeTarget(shown, "ABC", 80, 0, 210), "GHI");
assert.equal(box.swipeTarget(shown, "GHI", -80, 0, 210), "ABC");
assert.equal(box.swipeTarget(shown, "OTHER", -80, 0, 210), "ABC");
assert.equal(box.swipeTarget(shown, "ABC", -40, 0, 210), null);
assert.equal(box.swipeTarget(shown, "ABC", -80, -60, 210), null);
assert.equal(box.swipeTarget(shown, "ABC", -80, 0, 550), null);
assert.equal(box.swipeTarget(["ABC"], "ABC", -80, 0, 210), null);
assert.equal(box.swipeTarget([], "ABC", -80, 0, 210), null);
const events = {};
const capture = {isConnected: true, addEventListener: (name, callback) => {events[name] = callback;}};
box.state = {loading: false};
box.el = {input: {}};
box.shownWatchSymbols = () => shown;
const actions = [];
box.loadChart = (symbol) => actions.push(symbol);
box.bindChartSwipe(capture, "ABC", () => actions.push("clear"));
events.touchstart({touches: [{identifier: 1, clientX: 140, clientY: 35}], timeStamp: 0});
events.touchend({touches: [], changedTouches: [{identifier: 1, clientX: 60, clientY: 30}],
  timeStamp: 210, preventDefault: () => actions.push("handled")});
assert.deepEqual(actions, ["handled", "clear", "DEF"]);
assert.equal(box.el.input.value, "DEF");
