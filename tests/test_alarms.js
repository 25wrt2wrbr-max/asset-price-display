// Price alarm: crossing rules, persistence, and staying armed across charts.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const saved = new Map();
const localStorage = { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v), removeItem: k => saved.delete(k) };
const rung = [];
function open() {
  const ctx = vm.createContext({ localStorage, document: { getElementById: () => null, title: 't', addEventListener() {} },
    state: { data: null }, setInterval() {} });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/alarms.js'), 'utf8'), ctx);
  vm.runInContext('ringAlarm = (a) => rung.push(a.symbol + ":" + a.fired.dir); loadAlarms();', Object.assign(ctx, { rung }));
  return ctx;
}
const bar = (symbol, c, extra = {}) => ({ symbol, name: symbol, points: [{ t: 1, c: 1 }, { t: 2, c }], ...extra });

let app = open();
assert.equal(app.alarmCrossed(99, 100, 100), 'up');
assert.equal(app.alarmCrossed(101, 100, 100), 'down');
assert.equal(app.alarmCrossed(100, 101, 100), null);   // starting on the level is not a cross
assert.equal(app.alarmCrossed(98, 99, 100), null);

app.addAlarm(bar('BTC-USD', 90), 100);    // above: wait for a rise
app.addAlarm(bar('AAPL', 200), 180);      // below: wait for a fall
app.checkAlarms(bar('AAPL', 210));        // another asset charted: BTC alarm still armed
assert.deepEqual(rung, []);

app = open();                              // reload the page: alarms survive
app.checkAlarms(bar('BTC-USD', 150, { cached: true }));  // a disk copy never fires
app.checkAlarms(bar('btc-usd', 99));
assert.deepEqual(rung, []);
app.checkAlarms(bar('BTC-USD', 101));
assert.deepEqual(rung, ['BTC-USD:up']);
app.checkAlarms(bar('BTC-USD', 80));
app.checkAlarms(bar('BTC-USD', 120));
assert.deepEqual(rung, ['BTC-USD:up']);     // fires once
app.checkAlarms(bar('AAPL', 179.5));
assert.deepEqual(rung, ['BTC-USD:up', 'AAPL:down']);
assert.equal(vm.runInContext('alarms.filter(a => a.fired).length', open()), 2);

// Label-conditioned: cross ignored while label does not match.
rung.length = 0;
app = open();
app.addAlarm(bar('PSE:ALI', 25, { trend: { label: 'bearish' } }), 30, 'bullish');
app.checkAlarms(bar('PSE:ALI', 31, { trend: { label: 'bearish' } }));
assert.deepEqual(rung, []);  // crossed but still bearish
app.checkAlarms(bar('PSE:ALI', 32, { trend: { label: 'bullish' } }));
assert.deepEqual(rung, ['PSE:ALI:up']);

// A triggered alarm can be armed again, at the same price or a new one.
const firedId = vm.runInContext('alarms.find((a) => a.symbol === "BTC-USD").id', app);
assert.equal(app.rearmAlarm(firedId, 100).ok, true);
assert.equal(vm.runInContext('alarms.find((a) => a.id === ' + JSON.stringify(firedId) + ').fired', app), null);
app.checkAlarms(bar('BTC-USD', 130));          // still above 100: no new cross
assert.deepEqual(rung, ['PSE:ALI:up']);
app.checkAlarms(bar('BTC-USD', 90));
assert.deepEqual(rung, ['PSE:ALI:up', 'BTC-USD:down']);

assert.ok(vm.runInContext('alarms.find((a) => a.id === ' + JSON.stringify(firedId) + ').fired', app));
assert.equal(app.rearmAlarm(firedId, 150).ok, true);
assert.equal(vm.runInContext('alarms.find((a) => a.id === ' + JSON.stringify(firedId) + ').target', app), 150);
app.checkAlarms(bar('BTC-USD', 140));
assert.equal(rung.length, 2);
app.checkAlarms(bar('BTC-USD', 150));
assert.deepEqual(rung, ['PSE:ALI:up', 'BTC-USD:down', 'BTC-USD:up']);

// The price it sits on is not a new trigger. A blank price is not either.
app.state.data = bar('BTC-USD', 150);
assert.equal(app.rearmAlarm(firedId, 150).reason, 'now');
assert.ok(vm.runInContext('alarms.find((a) => a.id === ' + JSON.stringify(firedId) + ').fired', app));
assert.equal(app.rearmAlarm(firedId, 'nope').reason, 'bad');
assert.ok(vm.runInContext('alarms.find((a) => a.id === ' + JSON.stringify(firedId) + ').fired', app));

console.log('Price alarm crossing, reload, one-shot, label-gate and re-arm checks passed.');

// Close-only alarms: judged on settled daily closes, never on a live bar.
{
  rung.length = 0;
  const c = open();
  vm.runInContext('alarms = []', c);
  const day = (n) => n * 86400;
  const pts = (...cs) => cs.map((v, i) => ({ t: day(i + 1), c: v }));
  const live = (symbol, cs, basis = 'live', extra = {}) => ({ symbol, name: symbol, points: pts(...cs), lastBarBasis: basis, ...extra });
  assert.equal(c.closeMeets('above', 100, 100), true);
  assert.equal(c.closeMeets('below', 100.1, 100), false);

  // Armed mid-session at 95 with a 100 level: side above, waits past bar 3's day? No: bar 3 is live, bar 2 is the newest close.
  const a = c.addAlarm(live('AAPL', [90, 94, 95]), 100, '', true);
  assert.equal(a.side, 'above');
  assert.equal(a.afterT, day(2));
  c.checkAlarms(live('AAPL', [90, 94, 103]));          // live bar past the level: no ring
  assert.deepEqual(rung, []);
  c.checkAlarms(live('AAPL', [90, 94, 103], 'after')); // after-hours print: still not settled
  assert.deepEqual(rung, []);
  c.checkAlarms(live('AAPL', [90, 94, 99], 'close'));  // settled under the level: no ring, day judged
  assert.deepEqual(rung, []);
  assert.equal(vm.runInContext('alarms[0].afterT', c), day(3));
  c.checkAlarms(live('AAPL', [90, 94, 99, 104], 'live'));
  assert.deepEqual(rung, []);
  c.checkAlarms(live('AAPL', [90, 94, 99, 104, 101], 'live')); // day 4 settled at 104 while day 5 trades
  assert.deepEqual(rung, ['AAPL:up']);
  assert.equal(vm.runInContext('alarms[0].fired.price', c), 104);
  c.checkAlarms(live('AAPL', [90, 94, 99, 104, 110], 'close'));
  assert.deepEqual(rung, ['AAPL:up']);                 // once

  // A close from before arming never sets it off; a disk copy never counts.
  const b = c.addAlarm(live('BTC-USD', [120, 110, 105], 'live'), 100, '', true);
  assert.equal(b.side, 'below');
  c.checkAlarms(live('BTC-USD', [120, 110, 95], 'live'));          // live dip: no ring
  c.checkAlarms(live('BTC-USD', [120, 110, 95, 96], 'close', { cached: true }));
  assert.deepEqual(rung, ['AAPL:up']);
  c.checkAlarms(live('BTC-USD', [120, 110, 105, 97], 'live'));     // day 3 settled at 105
  assert.deepEqual(rung, ['AAPL:up']);
  c.checkAlarms(live('BTC-USD', [120, 110, 105, 97, 98], 'live')); // Binance day 4 settled at 97
  assert.deepEqual(rung, ['AAPL:up', 'BTC-USD:down']);

  // No basis word: no call. Label gate holds a settled close back.
  const g = c.addAlarm(live('PSE:ALI', [20, 21], 'close', { trend: { label: 'bearish' } }), 25, 'bullish', true);
  assert.equal(g.afterT, day(2));
  c.checkAlarms(live('PSE:ALI', [20, 21, 26], undefined));
  c.checkAlarms(live('PSE:ALI', [20, 21, 26], 'close', { trend: { label: 'bearish' } }));
  assert.equal(rung.length, 2);
  c.checkAlarms(live('PSE:ALI', [20, 21, 26, 27], 'close', { trend: { label: 'bullish' } }));
  assert.deepEqual(rung.slice(2), ['PSE:ALI:up']);

  // Re-armed with no live chart: the first live read sets the mark, no ring.
  assert.equal(c.rearmAlarm(a.id, 120).ok, true);
  assert.equal(vm.runInContext('alarms[0].afterT', c), null);
  c.checkAlarms(live('AAPL', [90, 94, 99, 104, 125, 126], 'live'));
  assert.equal(rung.length, 3);
  c.checkAlarms(live('AAPL', [90, 94, 99, 104, 125, 126], 'close'));
  assert.deepEqual(rung.slice(3), ['AAPL:up']);
  assert.match(c.alarmMessage(vm.runInContext('alarms[0]', c)), /closed the day at .*at or above your close alarm/);
  console.log('Close-only alarm checks passed.');
}
assert.equal(app.alarmDistance({last: 100, target: 90}).text, "10.0% away");
assert.equal(app.alarmDistance({last: 100, target: 105}).pct, 5);
assert.equal(app.alarmDistance({last: 0, target: 2}), null);
{
  const data = (cs) => ({symbol: "PAIR", lastBarBasis: "close", points: cs.map((c,i)=>({t:i+1,c}))});
  const alarm = app.addAlarm(data([90]), 100, "", true, false, 2);
  app.checkAlarms(data([90,100,99,101]));
  assert.equal(alarm.streak,1);
  assert.equal(alarm.fired,null);
  const newer = {...alarm,afterT:5,streak:0};
  assert.equal(app.mergeCloseProgress(alarm,newer),true);
  assert.equal(alarm.streak,0);
  assert.equal(app.mergeCloseProgress(alarm,{...newer,afterT:6,armedAt:200}),false);
  app.checkAlarms(data([90,100,99,101,80,105,105]));
  assert.equal(alarm.fired.t,7);
  assert.equal(app.rearmAlarm(alarm.id,105).ok,true);
  assert.equal(alarm.streak,0);
  assert.equal(app.trailStep({target:90,high:100,trail:.1},90,true),false);
}
