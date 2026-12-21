const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const handlers = {};
const messages = [];
let focused = false;
let shown = null;
const client = {
  focus: async () => { focused = true; },
  postMessage: (message) => messages.push(message),
};
const self = {
  location: { origin: 'http://localhost:8000' },
  registration: { scope: 'http://localhost:8000/' },
  clients: {
    claim: async () => {},
    matchAll: async () => [client],
    openWindow: async () => {},
  },
  addEventListener: (name, fn) => { handlers[name] = fn; },
  skipWaiting: async () => {},
};
const swCtx = vm.createContext({ self, URL });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/sw.js'), 'utf8'), swCtx);

const worker = {
  showNotification: async (title, options) => { shown = { title, options }; },
};
const ctx = vm.createContext({
  Notification: { permission: 'granted' },
  navigator: { serviceWorker: { getRegistration: async () => worker, addEventListener() {} } },
  window: { focus() {} },
  document: { getElementById: () => null, title: 'Asset Trends', addEventListener() {} },
  setInterval() {},
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/alarms.js'), 'utf8'), ctx);

(async () => {
  ctx.showAppNotification('Price alarm: AAPL', 'AAPL crossed 200.', 'apd-alarm-a', 'AAPL');
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(shown.title, 'Price alarm: AAPL');
  assert.equal(shown.options.data.symbol, 'AAPL');

  const notification = { data: { symbol: 'AAPL' }, close() {} };
  let waited;
  handlers.notificationclick({ notification, waitUntil: (promise) => { waited = promise; } });
  await waited;
  assert.equal(focused, true);
  assert.equal(JSON.stringify(messages), JSON.stringify([{ type: 'open-chart-symbol', symbol: 'AAPL' }]));
  console.log('Background notification checks passed.');
})().catch((err) => { console.error(err); process.exit(1); });
