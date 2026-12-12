"use strict";
// The alarm beep: a held beep survives the first click, and a short beep's
// sleep timer never cuts a longer one started after it.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

function open() {
  const log = [];
  const timers = [];
  class FakeAudio {
    constructor() { this.state = "suspended"; this.currentTime = 0; this.destination = {}; }
    resume() { log.push("resume"); return Promise.resolve().then(() => { this.state = "running"; }); }
    suspend() { log.push("suspend"); return Promise.resolve().then(() => { this.state = "suspended"; }); }
    createOscillator() {
      const ctx = this;
      return { frequency: {}, connect: (g) => g, start() { log.push("start:" + ctx.state); }, stop() {} };
    }
    createGain() { return { gain: {}, connect: (d) => d }; }
  }
  const activation = { hasBeenActive: false };
  const ctx = vm.createContext({
    localStorage: { getItem: () => null, setItem() {} },
    document: { getElementById: () => null, title: "t", addEventListener() {} },
    navigator: { userActivation: activation },
    window: { AudioContext: FakeAudio },
    state: { data: null }, setInterval() {},
    setTimeout: (fn, ms) => { timers.push({ fn, ms, live: true }); return timers.length; },
    clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].live = false; },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/alarms.js"), "utf8"), ctx);
  return { ctx, log, timers, activation };
}
const flush = () => new Promise((r) => setTimeout(r, 0));

(async () => {
  // 1. A beep asked for before any click is played on the first click, on a
  //    running context: nothing puts it to sleep before the tones end.
  {
    const { ctx, log, activation } = open();
    ctx.alarmBeep(880, 3, 0.2, 0.15, 0.25);       // page never clicked: held
    assert.deepEqual(log, []);
    activation.hasBeenActive = true;
    ctx.readyAlarmSound();                         // the first click
    await flush();
    const starts = log.filter((e) => e.startsWith("start"));
    assert.equal(starts.length, 3, "the held beep plays");
    assert.ok(starts.every((e) => e === "start:running"), "tones start on a running context");
    assert.equal(log.filter((e) => e === "suspend").length, 0, "no suspend before the beep ends: " + log.join(","));
  }
  // A click with no held beep still puts the context back to sleep.
  {
    const { ctx, log, activation } = open();
    activation.hasBeenActive = true;
    ctx.readyAlarmSound();
    await flush();
    assert.deepEqual(log, ["resume", "suspend"]);
  }
  // 2. One sleep timer: a long alarm started after a short beep is not cut
  //    by the short beep's timer.
  {
    const { ctx, timers, activation } = open();
    activation.hasBeenActive = true;
    ctx.alarmBeep(660, 1, 0.2, 0.1, 0.2);          // short: ~0.4 s
    await flush();
    ctx.alarmBeep(880, 6, 0.2, 0.15, 0.25);        // long: ~1.7 s
    await flush();
    const live = timers.filter((t) => t.live);
    assert.equal(live.length, 1, "one live sleep timer");
    assert.ok(live[0].ms >= 1650, "timer waits for the longer alarm: " + live[0].ms);
    // A short beep after a long one keeps the long one's end.
    ctx.alarmBeep(660, 1, 0.2, 0.1, 0.2);
    await flush();
    const live2 = timers.filter((t) => t.live);
    assert.equal(live2.length, 1);
    assert.ok(live2[0].ms >= 1000, "short beep does not pull the sleep earlier: " + live2[0].ms);
  }
  console.log("test_alarm_beep ok");
})().catch((e) => { console.error(e); process.exit(1); });
