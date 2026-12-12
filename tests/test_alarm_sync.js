// A firing the server saw reaches the open page without a reload.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const saved = new Map();
const rung = [];
let remote = [];
const ctx = vm.createContext({
  localStorage: { getItem: (k) => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v) },
  document: { getElementById: () => null, title: 't', addEventListener() {} },
  state: { data: null }, rung,
  requestJSON: async () => ({ alarms: remote }),
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/alarms.js'), 'utf8'), ctx);
vm.runInContext('ringAlarm = (a) => rung.push(a.symbol);', ctx);
const run = (code) => vm.runInContext(code, ctx);

(async () => {
  run('alarms = [{ id: "a", symbol: "AAPL", target: 100, last: 90, fired: null }]');
  const fired = { at: 1000, price: 101, dir: "up" };
  remote = [{ id: "a", symbol: "AAPL", target: 100, last: 101, fired }];
  await ctx.pullServerFirings();
  await ctx.pullServerFirings();
  assert.deepEqual(rung, ['AAPL']);                 // once, no reload
  assert.equal(run('alarms[0].fired.price'), 101);
  assert.ok(saved.get('apd-alarms').includes('101'));

  // An old answer must not undo "arm again", pending or already saved.
  run('alarms[0].fired = null; pendingRearm.add("a")');
  await ctx.pullServerFirings();
  run('pendingRearm.clear(); alarms[0].armedAt = 2000');
  await ctx.pullServerFirings();
  run('alarms[0].armedAt = 0; alarms[0].target = 120');
  await ctx.pullServerFirings();
  assert.deepEqual(rung, ['AAPL']);
  run('alarms = []');
  ctx.requestJSON = async () => ({ alarms: [], history: remote });
  await ctx.restoreAlarmsFromServer();
  await ctx.restoreAlarmsFromServer();
  assert.equal(run('loadAlarmHistory().filter(h => h.at === 1000).length'), 1);
  assert.equal(run('alarms.length'), 0);
  console.log('Alarm sync checks passed.');
})().catch((e) => { console.error(e); process.exit(1); });
