// Ondo overnight price on the page: per-share figure and its wording (core.js),
// the freshness chip (desk.js), the watchlist price (watchlist.js).
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const src = (f) => fs.readFileSync(path.join(__dirname, "..", "static", f), "utf8");
const pick = (text, name) => {
  const start = text.indexOf("function " + name + "(");
  assert.ok(start >= 0, name);
  let depth = 0, i = text.indexOf("{", start);
  for (; i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}" && --depth === 0) break;
  }
  return text.slice(start, i + 1);
};

const ctx = vm.createContext({ formatPrice: (v) => "$" + Number(v).toFixed(2) });
vm.runInContext([
  pick(src("core.js"), "ondoOvernightPrice"),
  pick(src("core.js"), "ondoOvernightWords"),
  pick(src("desk.js") + src("desk-watch.js"), "quoteFreshness"),
].join("\n"), ctx);

const d = {
  symbol: "DIS", lastBarBasis: "overnight", source: "Yahoo",
  points: [{ t: 1, c: 127.0 }, { t: 2, c: 128.0 }],
  ondoOvernight: { price: 129.8105 / 1.0100668, tokenPrice: 129.8105, sharesPerToken: 1.0100668, token: "DISon" },
};
assert.equal(ctx.ondoOvernightPrice(d).toFixed(2), "128.52");
assert.equal(ctx.ondoOvernightWords(d), "$129.81 a DISon token ÷ 1.0101 shares per token = $128.52 a share");
const chip = ctx.quoteFreshness(d);
assert.equal(chip.kind, "live");
assert.equal(chip.text, "overnight");
assert.match(chip.title, /1\.0101 shares per token/);
// No Ondo price: the overnight chip with the last close, as before.
const bare = ctx.quoteFreshness({ ...d, ondoOvernight: undefined });
assert.equal(bare.kind, "overnight");
assert.equal(ctx.ondoOvernightPrice({ ondoOvernight: { price: NaN } }), null);

// The watchlist row's price is the per-share overnight figure, not the token's.
const wctx = vm.createContext({
  ondoOvernightPrice: ctx.ondoOvernightPrice, dayFmt: { format: () => "Sep 1" },
  toDate: (t) => new Date(t * 1000), SPAN_WORDS: {}, RANGE: "3mo",
});
vm.runInContext(pick(src("watchlist.js") + src("watchlist-order.js"), "quoteSummary"), wctx);
const row = wctx.quoteSummary(d);
assert.equal(row.price.toFixed(2), "128.52");
assert.equal(row.diff, 1.0);  // window move stays close to close
assert.equal(wctx.quoteSummary({ ...d, ondoOvernight: null }).price, 128.0);
console.log("ondo overnight: ok");
vm.runInContext(pick(src("core.js"), "ondoGapPct"), ctx);
assert.equal(ctx.ondoGapPct(d).toFixed(2), "0.40");
assert.equal(ctx.ondoGapPct({...d, lastBarBasis: "live"}), null);
assert.equal(ctx.ondoGapPct({...d, cached: true}), null);
assert.equal(ctx.ondoGapPct({...d, ondoOvernight: {price: 64}}), -50);
