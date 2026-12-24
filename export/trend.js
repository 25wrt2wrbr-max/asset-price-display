/*
 * trend.js -- the price-trend classifier, ported to standalone JavaScript.
 *
 * This is a faithful port of the project's Python `trend.py` (the classifier)
 * and `onset.py` (the "since when" walk). Same formulas, thresholds and edge
 * cases. It has NO dependencies -- no npm, no build
 * step, no server -- so it can be dropped into any hosted site as a plain
 * <script> tag, or imported with `import { classify } from "./trend.js"`.
 *
 *   const { classify, onset } = Trend;
 *   const v = classify(closes, volumes);
 *   // { label: "bullish", score: 0.4, confidence: "strong", bars: 63,
 *   //   agreement: "4/4", components: { momentum: 0.42, trend: 0.51, ... } }
 *
 * `closes` is oldest-first. `volumes` is optional and accepted for
 * compatibility; it never votes.
 *
 * Version 6. The whole series given is the window -- every bar
 * the chart draws counts. Volatility and return rhythm are estimated from the
 * series itself. One volatility-scaled drift signal decides the label; the
 * other measurements remain diagnostics rather than fixed-weight voters.
 *
 *     signal              what it measures
 *     ------------------  -----------------------------------------------
 *     adaptive drift      HAC-corrected drift in this series' own volatility
 *     diagnostics         regression, efficiency and range
 *
 * The score is tanh(t / sqrt(62)): drift in this asset's own volatility units,
 * on the fixed reference of the 62 returns in a 63-bar three-month chart.
 * The fixed reference keeps the ±0.25 and ±0.15 bands meaningful on 1mo,
 * 1yr, 2y and 5y charts; dividing by the drawn window's own return count
 * made long spans almost unable to earn a label. Drift weights combine the oldest-bar ramp with a decay
 * based on absolute returns, scaled by their mean and local efficiency, capped at
 * three units per bar. A Bartlett HAC standard error includes all signed
 * autocovariances through floor(sqrt(return count)), up to the last available
 * lag. Total variance stays at or above the unadjusted weighted variance.
 * Entry and hold bands retain separate evidence gates. The hold decision is
 * recovered from this same series' recent prefixes.
 *
 * The score is not a probability and the label is not a forecast.
 *
 * See trend.py for the full reasoning. export/verify_parity.py compares the
 * two implementations digit for digit.
 */

/* eslint-disable no-var */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Trend = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // The bar count a chart falls back to when its window holds fewer than two
  // bars. Not a scoring threshold any more.
  var MIN_BARS = 50;

  // Below this many bars a walk's tested window is the data floor (onset's
  // censoring rule).
  var MIN_RETURNS = 10;

  // The fewest log returns a drift t-statistic can be measured over.
  var MIN_RETURNS_T = 3;

  var WEIGHTS = {
    momentum: 0.40,
    trend: 0.25,
    efficiency: 0.20,
    range: 0.15,
  };

  // Fixed score denominator: the 62 returns of the validated 63-bar chart.
  var SCORE_RETURNS = 62;

  // Entry and hold bands (see the header).
  var ENTER_SCORE = 0.25;
  var ENTER_T = 1.96;
  var HOLD_SCORE = 0.15;
  var HOLD_T = 1.00;
  var HOLD_BARS = 10;
  var CALL_THRESHOLD = ENTER_SCORE;
  var STRONG_THRESHOLD = 0.45;
  // A label whose last two weeks ran against it is tagged, never changed.
  var PULLBACK_BARS = 10;
  var PULLBACK_AVG = 20;

  // The share of the window phased in from the oldest bar.
  var FADE_IN = 0.25;

  var Z95 = 1.6448536269514722;

  // ------------------------------------------------------------------ helpers

  function _clamp(x, lo, hi) {
    if (lo === undefined) lo = -1.0;
    if (hi === undefined) hi = 1.0;
    return x < lo ? lo : x > hi ? hi : x;
  }

  // Python's sum() adds left to right; so does this, so the floats match.
  function sum(xs) {
    var s = 0;
    for (var i = 0; i < xs.length; i++) s += xs[i];
    return s;
  }

  // Round half to even, like Python's round(), so exported numbers match the
  // Python implementation digit for digit.
  function roundHalfEven(x, digits) {
    if (!isFinite(x)) return x;
    var f = Math.pow(10, digits);
    var y = x * f;
    var floorY = Math.floor(y);
    var frac = y - floorY;
    var rounded;
    if (frac > 0.5) rounded = floorY + 1;
    else if (frac < 0.5) rounded = floorY;
    else rounded = floorY % 2 === 0 ? floorY : floorY + 1;
    return rounded / f;
  }

  function round4(x) {
    return roundHalfEven(x, 4);
  }

  // Student-t quantile (Cornish-Fisher), the small-sample penalty.
  function tcrit(df, z) {
    var g1 = (Math.pow(z, 3) + z) / 4.0;
    var g2 = (5 * Math.pow(z, 5) + 16 * Math.pow(z, 3) + 3 * z) / 96.0;
    var g3 = (3 * Math.pow(z, 7) + 19 * Math.pow(z, 5) + 17 * Math.pow(z, 3) - 15 * z) / 384.0;
    return z + g1 / df + g2 / Math.pow(df, 2) + g3 / Math.pow(df, 3);
  }

  // Weights for m returns, oldest first: a linear fade-in, then 1.0.
  function ramp(m) {
    var k = Math.max(1, roundHalfEven(m * FADE_IN, 0));
    var out = [];
    for (var i = 0; i < m; i++) out.push(Math.min(1.0, (i + 1) / (k + 1)));
    return out;
  }

  function logReturns(closes) {
    var lr = [];
    for (var i = 1; i < closes.length; i++) lr.push(Math.log(closes[i] / closes[i - 1]));
    return lr;
  }

  // --------------------------------------------------------------- components

  // Momentum and drift t: ramp and activity-weighted returns over a
  // Bartlett HAC standard error.
  function stats(closes) {
    var m = closes.length - 1;
    if (m < MIN_RETURNS_T) return { momentum: null, t: null };
    var lr = logReturns(closes);
    var mu = sum(lr) / m;
    var dev = [];
    for (var i = 0; i < m; i++) dev.push(Math.pow(lr[i] - mu, 2));
    var variance = sum(dev) / (m - 1);
    var sigma = Math.sqrt(variance);
    if (sigma <= 1e-9) {
      if (lr.every(function (r) { return r > 1e-12; })) return { momentum: null, t: Infinity };
      if (lr.every(function (r) { return r < -1e-12; })) return { momentum: null, t: -Infinity };
      return { momentum: null, t: 0.0 };
    }
    var w = ramp(m);
    var absReturns = lr.map(Math.abs);
    var meanAbs = sum(absReturns) / m;
    var decay = Math.LN2 / m;
    var span = Math.max(2, Math.floor(Math.sqrt(m)));
    var elapsed = 0.0;
    for (var j = m - 1; j >= 0; j--) {
      w[j] *= Math.exp(-decay * elapsed);
      var start = Math.max(0, j + 1 - span);
      var path = sum(absReturns.slice(start, j + 1));
      var efficiency = path && j ? Math.abs(sum(lr.slice(start, j + 1))) / path : 0.5;
      elapsed += Math.min(3, (0.5 + efficiency) * absReturns[j] / meanAbs);
    }
    var squares = [], wr = [];
    for (var k = 0; k < m; k++) { squares.push(w[k] * w[k]); wr.push(w[k] * lr[k]); }
    var baseVariance = variance * sum(squares);
    var varianceSum = baseVariance;
    var maxLag = Math.min(m - 1, Math.floor(Math.sqrt(m)));
    for (var lag = 1; lag <= maxLag; lag++) {
      var products = 0.0, weightProducts = 0.0;
      for (var p = lag; p < m; p++) {
        products += (lr[p] - mu) * (lr[p - lag] - mu);
        weightProducts += w[p] * w[p - lag];
      }
      var cov = products / (m - 1);
      var bartlett = 1.0 - lag / (maxLag + 1.0);
      varianceSum += 2.0 * bartlett * cov * weightProducts;
    }
    varianceSum = Math.max(varianceSum, baseVariance);
    var z = sum(wr) / Math.sqrt(varianceSum);
    var t = z * Z95 / tcrit(m - 1, Z95);
    return { momentum: _clamp(t / 3.0), t: t };
  }

  // Weighted log-price regression, scaled by this series' own volatility.
  function regr2(closes) {
    var n = closes.length;
    if (n < 3) return { score: null, r2: null };
    var w = ramp(n - 1);
    var pw = [w[0] * 0.5].concat(w);
    var y = closes.map(function (c) { return Math.log(c); });
    var tw = sum(pw);
    var ax = [], ay = [];
    for (var i = 0; i < n; i++) { ax.push(pw[i] * i); ay.push(pw[i] * y[i]); }
    var mx = sum(ax) / tw;
    var my = sum(ay) / tw;
    var sxx = 0, sxy = 0, syy = 0;
    for (var j = 0; j < n; j++) {
      var dx = j - mx, dy = y[j] - my;
      sxx += pw[j] * dx * dx;
      sxy += pw[j] * dx * dy;
      syy += pw[j] * dy * dy;
    }
    if (sxx <= 0 || syy <= 1e-18) return { score: null, r2: null };
    var r2 = (sxy * sxy) / (sxx * syy);
    var slope = sxy / sxx;
    var returns = logReturns(closes);
    var mean = sum(returns) / returns.length;
    var deviations = [];
    for (var q = 0; q < returns.length; q++) deviations.push(Math.pow(returns[q] - mean, 2));
    var vol = Math.sqrt(sum(deviations) / Math.max(1, returns.length - 1));
    var scaledMove = vol > 1e-9 ? slope * (n - 1) / (vol * Math.sqrt(n - 1))
                                : (slope >= 0 ? Infinity : -Infinity);
    return { score: Math.tanh(scaledMove) * r2, r2: r2 };
  }

  // Weighted efficiency ratio: weighted net log move / weighted path.
  function effr(closes) {
    var m = closes.length - 1;
    if (m < 1) return null;
    var w = ramp(m);
    var lr = logReturns(closes);
    var p = [], q = [];
    for (var i = 0; i < m; i++) { p.push(w[i] * Math.abs(lr[i])); q.push(w[i] * lr[i]); }
    var path = sum(p);
    if (path <= 1e-12) return null;
    return _clamp(sum(q) / path);
  }

  // Last close's position in the window's [low, high], as [-1, +1].
  function rng(closes) {
    var lo = Math.min.apply(null, closes);
    var hi = Math.max.apply(null, closes);
    if (hi <= lo) return null;
    return ((closes[closes.length - 1] - lo) / (hi - lo) - 0.5) * 2.0;
  }

  // ------------------------------------------------------------------- scoring

  var ORDER = ["momentum", "trend", "efficiency", "range"];

  function evaluate(closes) {
    var s = stats(closes);
    var tr = regr2(closes);
    var raw = { momentum: s.momentum, trend: tr.score,
                efficiency: effr(closes), range: rng(closes) };
    var score = s.t === null || s.t === undefined ? 0.0
      : !isFinite(s.t) ? (s.t > 0 ? 1.0 : -1.0)
      : Math.tanh(s.t / Math.sqrt(SCORE_RETURNS));
    return { score: _clamp(score), t: s.t, raw: raw, r2: tr.r2 };
  }

  function zone(score, t) {
    if (t === null || t === undefined) return 0;
    if (score >= ENTER_SCORE && t >= ENTER_T) return 2;
    if (score <= -ENTER_SCORE && t <= -ENTER_T) return -2;
    if (score >= HOLD_SCORE && t >= HOLD_T) return 1;
    if (score <= -HOLD_SCORE && t <= -HOLD_T) return -1;
    return 0;
  }

  // True when a labelled window's newest bars ran against its label
  // (trend.pullback): a tag beside the label, never a change to it.
  function pullback(closes, sign) {
    var n = closes.length;
    if (!sign || n < Math.max(PULLBACK_BARS + 1, PULLBACK_AVG)) return false;
    var last = closes[n - 1];
    var total = 0.0;
    for (var i = n - PULLBACK_AVG; i < n; i++) total += closes[i];
    return (last - closes[n - 1 - PULLBACK_BARS]) * sign < 0 &&
           (last - total / PULLBACK_AVG) * sign < 0;
  }

  // Share of the entry bar met on the score's side (trend.progress).
  function progress(score, t) {
    if (t === null || t === undefined || !score) return 0.0;
    var side = score > 0 ? 1 : -1;
    var tPart = !isFinite(t) && t * side > 0 ? 1.0 : Math.max(0.0, t * side / ENTER_T);
    return round4(Math.min(score * side / ENTER_SCORE, tPart));
  }

  /**
   * Score a daily close series; the whole series is the window.
   *
   * @param {number[]} closes  oldest-first daily closes
   * @param {number[]|null} [volumes]  accepted, never votes
   */
  function classify(closes, volumes) {
    closes = (closes || []).map(function (c) { return Number(c); });
    var n = closes.length;
    if (!n) throw new Error("No closes to classify.");
    for (var q = 0; q < n; q++) {
      if (!(closes[q] > 0)) throw new Error("Prices must be positive.");
    }

    var ev = evaluate(closes);
    var score = ev.score, t = ev.t, raw = ev.raw;
    var zoneNow = zone(score, t);

    var sign = 0, held = false;
    if (Math.abs(zoneNow) === 2) sign = zoneNow / 2;
    else if (zoneNow !== 0) {
      var side = zoneNow > 0 ? 1 : -1;
      for (var back = 1; back <= HOLD_BARS; back++) {
        if (n - back < 2) break;
        var e = evaluate(closes.slice(0, n - back));
        var z = zone(e.score, e.t);
        if (z * side <= 0) break;
        if (Math.abs(z) === 2) { sign = side; held = true; break; }
      }
    }
    var label = sign === 1 ? "bullish" : sign === -1 ? "bearish" : "neutral";

    var mag = Math.abs(score);
    var confidence;
    if (sign) confidence = mag >= STRONG_THRESHOLD ? "strong" : !held ? "moderate" : "holding";
    else confidence = mag >= 0.10 ? "weak" : "flat";

    var direction = score > 0 ? 1 : score < 0 ? -1 : 0;
    var voting = [];
    for (var v = 0; v < ORDER.length; v++) {
      var x = raw[ORDER[v]];
      if (x !== null && x !== undefined && x !== 0) voting.push(x);
    }
    var agreement = null;
    if (direction !== 0 && voting.length) {
      var agree = 0;
      for (var a = 0; a < voting.length; a++) if ((voting[a] > 0) === (direction > 0)) agree++;
      agreement = agree + "/" + voting.length;
    }

    var components = {};
    for (var c = 0; c < ORDER.length; c++) {
      var val = raw[ORDER[c]];
      components[ORDER[c]] = val === null || val === undefined ? null : round4(val);
    }
    if (ev.r2 !== null && ev.r2 !== undefined) components.r2 = round4(ev.r2);

    var significance = null;
    if (t !== null && t !== undefined) {
      significance = !isFinite(t) ? (t > 0 ? 99.0 : -99.0) : round4(t);
    }

    return {
      label: label,
      score: round4(score),
      confidence: confidence,
      bars: n,
      agreement: agreement,
      significance: significance,
      held: held,
      lean: !sign && zoneNow === 1 ? "bullish" : !sign && zoneNow === -1 ? "bearish" : null,
      progress: progress(score, t),
      pullback: pullback(closes, sign),
      components: components,
    };
  }

  // --------------------------------------------------------------------- onset
  // Port of onset.py: when did the current run of like labels begin?

  var WINDOW_DAYS = 90;
  var WINDOW_MONTHS = 3;
  var DAY = 86400;

  // Why-did-it-turn read: the span behind a run's first bar, and how big a move
  // counts as a move. Mirrors TURN_BARS / TURN_MOVE in onset.py.
  var TURN_BARS = 20;
  var TURN_MOVE = 0.02;

  // The UTC midnight of the day `ts` falls in.
  function dayStart(ts) {
    return ts - (ts % DAY);
  }

  // The UTC midnight of the day `months` calendar months before `ts`'s day.
  // This is Yahoo's own `range=` rule: `range=3mo` is three *calendar* months
  // back from today, not ninety days. Month arithmetic is not day arithmetic,
  // and the difference is a couple of trading sessions -- enough to cross the
  // classifier's 63-bar regime boundary. Different chart and table windows
  // can yield different answers about the same series.
  function monthsBack(ts, months) {
    var d = new Date(dayStart(ts) * 1000);
    var year = d.getUTCFullYear();
    var month = d.getUTCMonth() + 1 - months;
    while (month <= 0) { month += 12; year -= 1; }
    var day = d.getUTCDate();
    var lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
    if (day > lastDay) day = lastDay;
    return Date.UTC(year, month - 1, day) / 1000;
  }

  // Bar indices for a window ending at bar `end`, measured back from
  // `anchor` (a unix timestamp in seconds). `months` asks for a
  // calendar-months window (Yahoo's own spans); without it the window is the
  // ninety-day one.
  function windowIndices(stamps, end, anchor, months) {
    var cutoff = months ? monthsBack(anchor, months)
                         : anchor - WINDOW_DAYS * DAY;
    var start = null;
    for (var i = 0; i <= end; i++) {
      if (stamps[i] >= cutoff) { start = i; break; }
    }
    if (start === null || end - start + 1 < 2) {
      start = Math.max(0, end + 1 - Math.max(2, MIN_BARS));
    }
    var out = [];
    for (var j = start; j <= end; j++) out.push(j);
    return out;
  }

  // The window the chart draws today -- the badge's own window.
  function windowNow(stamps, end, now, months) {
    var anchor = now === undefined ? Math.floor(Date.now() / 1000) : now;
    return windowIndices(stamps, end, anchor, months);
  }

  // The window the chart would have drawn on the day of bar `end`.
  function windowAt(stamps, end, months) {
    return windowIndices(stamps, end, stamps[end], months);
  }

  // The verdict over the bars `idx` names, or null when it cannot be scored.
  function labelOver(closes, volumes, idx) {
    var cs = [], vs = [];
    try {
      for (var i = 0; i < idx.length; i++) {
        cs.push(closes[idx[i]]);
        vs.push(volumes ? volumes[idx[i]] : 0);
      }
      return classify(cs, vs).label;
    } catch (e) {
      return null;
    }
  }

  // The badge's own call on the latest bar: label, score, confidence, window.
  function current(stamps, closes, volumes, now, months) {
    var n = closes.length;
    if (n < 3 || stamps.length !== n) return null;
    var used = windowNow(stamps, n - 1, now, months);
    var cs = [], vs = [];
    for (var i = 0; i < used.length; i++) {
      cs.push(closes[used[i]]);
      vs.push(volumes ? volumes[used[i]] : 0);
    }
    var call;
    try {
      call = classify(cs, vs);
    } catch (e) {
      return null;
    }
    return {
      label: call.label,
      score: call.score,
      confidence: call.confidence,
      window: used.length,
      bars: n,
    };
  }

  /**
   * When the current run of `want` labels began, or null if it is not running.
   *
   * `want` is "bullish" or "bearish" (a falling bond yield is a bearish run of
   * the same algorithm applied to the yield's own numbers).
   *
   * @param {number[]} stamps  unix timestamps (seconds), oldest-first
   * @param {number[]} closes  oldest-first
   * @param {number[]} [volumes] oldest-first
   * @param {string} [want="bullish"]
   * @param {number} [now]  override for "today" (unix seconds)
   * @param {number} [months]  calendar-months window (Yahoo's own spans)
   */
  function onset(stamps, closes, volumes, want, now, months) {
    if (want === undefined) want = "bullish";
    volumes = volumes || [];
    var n = closes.length;
    if (n < 3 || stamps.length !== n) return null;

    var last = n - 1;
    // Inclusion is the badge's own window.
    if (labelOver(closes, volumes, windowNow(stamps, last, now, months)) !== want) return null;

    // The walk's first step reads the latest bar through the anchored window.
    var anchored = labelOver(closes, volumes, windowAt(stamps, last, months)) === want;

    // Port of onset.onset's _covered: a bar whose window cutoff is before the
    // first fetched stamp has no full window, so the walk stops there and the
    // date is a floor (same rule as the label strip).
    function covered(end) {
      var cutoff = months ? monthsBack(stamps[end], months)
                          : stamps[end] - WINDOW_DAYS * DAY;
      return dayStart(stamps[0]) <= cutoff;
    }
    var start = last;
    var hitFloor = false;
    while (start - 1 >= 0) {
      if (!covered(start - 1)) { hitFloor = true; break; }
      if (labelOver(closes, volumes, windowAt(stamps, start - 1, months)) !== want) break;
      start -= 1;
    }

    var used = windowNow(stamps, last, now, months);
    var cs = [], vs = [], spark = [], sparkVols = [];
    var hasVolume = false;
    for (var i = 0; i < used.length; i++) {
      cs.push(closes[used[i]]);
      var vv = volumes && used[i] < volumes.length ? Number(volumes[used[i]] || 0) : 0;
      vs.push(vv);
      spark.push(Number(closes[used[i]].toPrecision(6)));
      sparkVols.push(vv);
      if (vv > 0) hasVolume = true;
    }
    var score = null, pulling = null, nowCall = null;
    try {
      nowCall = classify(cs, vs);
      score = nowCall.score;
      pulling = nowCall.pullback;
    } catch (e) {
      score = null;
    }

    // A missing volume is not a zero-volume session, so the turnover is left
    // as null rather than 0.0.
    var volume = volumes[last];
    var turnover = volume ? closes[last] * volume : null;

    // Why the run began: read at its first bar, over the bars before it, never
    // over today's -- the question is what changed when the label flipped.
    var why = hitFloor ? {manner: null, move: null} : turn(closes, start, want);

    // The data floor: below MIN_RETURNS + 1 bars the tested window cannot
    // carry the momentum signal, so a stop there is the walk running out of
    // judgable history, rather than finding a bar against the run. The date is
    // a floor; say so.
    return {
      since: stamps[start],
      run: last - start + 1,
      censored: start <= MIN_RETURNS || hitFloor,
      anchored: anchored,
      manner: why.manner,
      turnMove: why.move === null ? null : round4(why.move),
      pullback: pulling,
      score: score,
      bars: n,
      last: stamps[last],
      price: closes[last],
      turnover: turnover,
      window: used.length,
      // The window's first drawn close. (windowFirst, price) is the pair a
      // caller's three-month move is computed from -- a percentage for a
      // price, points for a yield; the caller knows which it asked about.
      windowFirst: used.length ? closes[used[0]] : null,
      spark: spark,
      sparkVol: hasVolume ? sparkVols.map(function (v) { return Number(v.toPrecision(4)); }) : null,
      significance: nowCall ? nowCall.significance : null,
    };
  }

  /**
   * Did the series itself move when the run began, or only the window's base?
   * Port of onset.turn: read at the run's first bar over the TURN_BARS bars
   * before it, signed in the run's own direction.
   */
  function turn(closes, start, want) {
    if (start < TURN_BARS) return {manner: null, move: null};
    var base = closes[start - TURN_BARS];
    if (!(base > 0)) return {manner: null, move: null};
    var move = closes[start] / base - 1.0;
    if (want === "bearish") move = -move;
    if (move >= TURN_MOVE) return {manner: "turn", move: move};
    if (move <= -TURN_MOVE) return {manner: "against", move: move};
    return {manner: "flat", move: move};
  }

  function maxFn(a) {
    return Math.max.apply(null, a);
  }
  function minFn(a) {
    return Math.min.apply(null, a);
  }

  return {
    classify: classify,
    onset: onset,
    current: current,
    windowNow: windowNow,
    windowAt: windowAt,
    monthsBack: monthsBack,
    constants: {
      MIN_BARS: MIN_BARS,
      MIN_RETURNS: MIN_RETURNS,
      MIN_RETURNS_T: MIN_RETURNS_T,
      SCORE_RETURNS: SCORE_RETURNS,
      ENTER_SCORE: ENTER_SCORE,
      ENTER_T: ENTER_T,
      HOLD_SCORE: HOLD_SCORE,
      HOLD_T: HOLD_T,
      HOLD_BARS: HOLD_BARS,
      FADE_IN: FADE_IN,
      WEIGHTS: WEIGHTS,
      CALL_THRESHOLD: CALL_THRESHOLD,
      STRONG_THRESHOLD: STRONG_THRESHOLD,
      PULLBACK_BARS: PULLBACK_BARS,
      PULLBACK_AVG: PULLBACK_AVG,
      WINDOW_DAYS: WINDOW_DAYS,
      WINDOW_MONTHS: WINDOW_MONTHS,
      TURN_BARS: TURN_BARS,
      TURN_MOVE: TURN_MOVE,
    },
  };
});
