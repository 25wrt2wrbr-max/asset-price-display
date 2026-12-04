// A connection that is never answered must not cost a read (2026-12-03).
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const source = fs.readFileSync(path.join(__dirname, "..", "pse_bars.py"), "utf8");

function script(name) {
  const body = source.split(name + ' = """')[1].split('"""')[0];
  const values = { symbol: '"PSE:X"', symbols: '["PSE:X"]', tf: '"1D"', count: "5",
                   deadline: "6000", settle: "50", socket: '"wss://x"' };
  // Python's own string escapes, then its % formatting.
  return body.replace(/\\\\/g, "\\")
    .replace(/%\((\w+)\)[sd]/g, (m, k) => values[k]).replace(/%%/g, "%");
}

async function run(name, deadOnes, refuse) {
  const made = [];
  class Fake {
    constructor() {
      made.push(this);
      this.closed = false;
      if (made.length > deadOnes) setTimeout(() => this.onopen && this.onopen(), 10);
      else if (refuse) setTimeout(() => this.onerror && this.onerror(), 5);
    }
    close() { this.closed = true; }
    send(text) {
      if (this.answered || !text.includes("create_series")) return;
      this.answered = true;
      const sid = JSON.parse(text.slice(text.indexOf("{"))).p[0];
      const frame = (m, p) => {
        const s = JSON.stringify({ m, p });
        this.onmessage({ data: "~m~" + s.length + "~m~" + s });
      };
      setTimeout(() => {
        frame("timescale_update", [sid, { sds_1: { s: [{ i: 0, v: [1, 1, 1, 1, 2, 3] }] } }]);
        frame("series_completed", [sid, "sds_1"]);
      }, 10);
    }
  }
  const out = JSON.parse(await new Function("WebSocket", "return " + script(name))(Fake));
  return { out, made };
}

(async () => {
  for (const name of ["WS_SCRIPT", "BATCH_SCRIPT"]) {
    const { out, made } = await run(name, 3);
    assert.strictEqual(out.kind, "ok", name);
    assert.strictEqual(made.length, 4, name);
    assert(made.every((s) => s.closed), name + ": every socket closed");
    const healthy = await run(name, 0);
    assert.strictEqual(healthy.made.length, 1, name);
  }
  // Refused outright (no network): an error at once, not a wait for the deadline.
  class Refused {
    constructor() { setTimeout(() => this.onerror && this.onerror(), 5); }
    close() {}
  }
  for (const name of ["WS_SCRIPT", "BATCH_SCRIPT"]) {
    const began = Date.now();
    const out = JSON.parse(await new Function("WebSocket", "return " + script(name))(Refused));
    assert.strictEqual(out.kind, "error", name);
    assert(Date.now() - began < 4000, name + ": refused quickly");
  }
  // A few quick refusals, then an answer: the read still succeeds.
  for (const name of ["WS_SCRIPT", "BATCH_SCRIPT"]) {
    const { out } = await run(name, 3, true);
    assert.strictEqual(out.kind, "ok", name + ": refused three times");
  }
  console.log("ok");
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
