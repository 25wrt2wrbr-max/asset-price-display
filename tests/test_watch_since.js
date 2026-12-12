const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const ctx = vm.createContext({localStorage: {getItem: () => null, setItem() {}, removeItem() {}}, setInterval: () => {}});
for (const file of ['verdict', 'watchlist']) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static', file + '.js'), 'utf8'), ctx);
}
const day = 86400000;
const item = { addedAt: 10 * day, addedPrice: 100, addedLabel: 'bullish' };
const fresh = { points: [{ c: 110 }] };
const text = ctx.watchSinceText(item, fresh, 13.5 * day);
assert.ok(text.startsWith('Added 3d ago · bullish · '), text);
assert.ok(text.includes('10'), text);
// stale or cached data must not print a move
assert.equal(ctx.watchSinceText(item, { points: [{ c: 110 }], cached: true }, 13 * day), 'Added 3d ago · bullish');
assert.equal(ctx.watchSinceText({ addedAt: 10 * day }, fresh, 10.2 * day), 'Added <1d ago');
assert.equal(ctx.watchSinceText({}, fresh, 1), '');
console.log('watch since ok');
