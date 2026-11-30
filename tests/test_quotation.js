// Foreign-net line: peso words and a note only for a Philippine ticker.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/quotation.js"), "utf8"), ctx);
assert.equal(ctx.pesoWords(-53843357), "−₱53.8 million");
assert.equal(ctx.pesoWords(152087567), "+₱152.1 million");
assert.equal(vm.runInContext(
  'quotation = { ok: true, date: "2026-11-27", names: { BDO: -53843357 } }; quotationNote("PSE:BDO").text',
  ctx), "foreign −₱53.8 million");
assert.equal(vm.runInContext('quotationNote("AAPL")', ctx), null);
assert.equal(vm.runInContext(
  'quotationSummary({ok:true, date:"2026-11-27", foreignNet:-4605390546.88, advances:81, declines:79, unchanged:75})',
  ctx), "2026-11-27: market foreign net −₱4.61 billion. 81 up, 79 down, 75 unchanged.");
assert.equal(vm.runInContext(
  'quotation = {ok:true, date:"2026-11-27", names:{}, blocks:[{symbol:"ICT", price:769.01, volume:313590, value:1}]}; quotationNote("PSE:ICT").text',
  ctx), "block 313,590 shares");
console.log("quotation note checks passed");
