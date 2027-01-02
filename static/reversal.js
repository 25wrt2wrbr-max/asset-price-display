/* Twin of reversal.replay: the label whose neutral and bearish points follow
   the price. The rule comes with the chart (`trend.reversal.rule`), so no
   setting is kept here. tests/test_reversal.py compares the two. */
const Reversal = (() => {
  const DAY = 86400, WARMUP = 10, MIN_MOVE = 1e-4, BEAR = 1.5;
  function replay(allDays, allCloses, r) {
    const last = allDays.length - 1;
    if (last < 0) return null;
    let start = 0;
    while (allDays[start] < allDays[last] - r.lookback * DAY) start += 1;
    // Saturday and Sunday in Manila, left out where the rule says so.
    const used = (_, i) => !r.weekdays || (Math.floor((allDays[start + i] + 8 * 3600) / DAY) + 3) % 7 < 5;
    const days = allDays.slice(start).filter(used), logs = allCloses.slice(start).filter(used).map(Math.log);
    if (days.length < WARMUP + 2) return null;
    if (logs.some((v) => !Number.isFinite(v))) return null;
    const total = [0];
    for (let i = 1; i < logs.length; i++) total.push(total[i - 1] + Math.abs(logs[i] - logs[i - 1]));
    let label = "neutral", low = logs[WARMUP], high = low;
    let buy = Infinity, sell = -Infinity, streak = 0, base = 0;
    for (let i = WARMUP; i < logs.length; i++) {
      const price = logs[i];
      while (days[base] < days[i] - r.window * DAY) base += 1;
      const bars = Math.max(1, i - base);
      const move = Math.max(MIN_MOVE, (total[i] - total[base]) / bars);
      if (label === "bullish") {
        high = Math.max(high, price);
        if (price < sell) {
          label = "neutral"; low = price; streak = 0; buy = price + r.rise * move;
        } else sell = Math.max(sell, price - r.trail * move);
      } else {
        low = Math.min(low, price); high = Math.max(high, price);
        buy = Math.min(buy, low + r.rise * move);
        streak = price >= buy ? streak + 1 : 0;
        if (streak >= r.confirm
            && (r.strength == null || price - logs[base] >= r.strength * move * Math.sqrt(bars))
            && (r.spike == null || Math.abs(price - logs[i - 1]) <= r.spike * move)
            && (!r.high || price >= Math.max(...logs.slice(Math.max(0, i - r.high + 1), i + 1)) - 1e-12)) {
          label = "bullish"; high = price; sell = price - r.trail * move;
        } else if (label === "bearish" && price >= buy) { label = "neutral"; high = price; }
      }
      if (label === "neutral" && price < high - BEAR * r.trail * move) label = "bearish";
    }
    return label === "bullish" ? { label, sellPoint: Math.exp(sell) } : { label, buyPoint: Math.exp(buy) };
  }
  return { replay };
})();
if (typeof module !== "undefined") module.exports = Reversal;
