"""The label whose points follow the price (`reversal.py`) and its browser twin."""
import json
import math
import random
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import flip
import reversal

ROOT = Path(__file__).resolve().parents[1]
DAY = 86400
RULE = reversal.Rule(2, 6, None, 0, 1, None)


def series(seed, n=420, drift=0.0, vol=0.02):
    rng = random.Random(seed)
    price, out = 50.0, []
    for _ in range(n):
        price *= math.exp(rng.gauss(drift, vol))
        out.append(price)
    return [DAY * (i + 1) for i in range(n)], out


def label(days, closes, rule=RULE, span="3mo", back=365):
    return reversal.replay(days, closes, len(closes) - 1, span, rule, back)


class ReplayTests(unittest.TestCase):
    def ramp(self):
        closes = [100 + (i % 2) for i in range(60)] + [101 * 1.01 ** i for i in range(1, 40)]
        return [DAY * (i + 1) for i in range(len(closes))], closes

    def test_a_pump_lifts_the_sell_point_and_a_dip_never_lowers_it(self):
        days, closes = self.ramp()
        first = label(days, closes)
        self.assertEqual(first["label"], "bullish")
        up = label(days + [days[-1] + DAY], closes + [closes[-1] * 1.05])
        self.assertGreater(up["sellPoint"], first["sellPoint"])
        dip = label(days + [days[-1] + DAY], closes + [closes[-1] * 0.99])
        self.assertEqual(dip["label"], "bullish")
        self.assertGreaterEqual(dip["sellPoint"], first["sellPoint"] - 1e-9)

    def test_the_first_day_line_is_the_neutral_point(self):
        for side, point, key in (("bullish", 90.0, "sellPoint"), ("bearish", 110.0, "buyPoint")):
            edge = "down" if side == "bullish" else "up"
            call = {"label": side, "reversal": {"changed": 5, key: point}}
            levels = {"label": side, "down": None, "up": None, edge: {"price": 99.0, "to": "neutral"}}
            self.assertEqual(reversal.settle(levels, call, 5)[edge]["price"], point)
            self.assertEqual(reversal.settle(levels, call, 6), levels)   # later days

        days, closes = self.ramp()
        turn = next(n for n in range(20, len(days)) if label(days[:n], closes[:n])["label"] == "bullish")
        first = label(days[:turn], closes[:turn])
        read = lambda c: label(days[:turn], c)["label"]
        shown = reversal.settle(flip.flips(closes[:turn], read),
                                {"label": "bullish", "reversal": first}, days[turn - 1])
        later = flip.flips(closes[:turn + 1], lambda c: label(days[:turn + 1], c)["label"])
        self.assertGreaterEqual(later["down"]["price"], shown["down"]["price"] * 0.9999)

    def test_one_close_under_the_sell_point_ends_bullish(self):
        days, closes = self.ramp()
        point = label(days, closes)["sellPoint"]
        out = label(days + [days[-1] + DAY], closes + [point * 0.995])
        self.assertNotEqual(out["label"], "bullish")
        self.assertEqual(out["changed"], days[-1] + DAY)

    def test_a_dump_lowers_the_buy_point_and_a_bounce_turns_the_label(self):
        closes = [100 + (i % 2) for i in range(60)]
        closes += [100 * 0.985 ** i for i in range(1, 30)]
        days = [DAY * (i + 1) for i in range(len(closes))]
        early, late = label(days[:70], closes[:70]), label(days, closes)
        self.assertEqual(late["label"], "bearish")
        self.assertLess(late["buyPoint"], early["buyPoint"])
        out = label(days + [days[-1] + DAY], closes + [late["buyPoint"] * 1.01])
        self.assertEqual(out["label"], "bullish")
        self.assertLess(late["buyPoint"], closes[70])

    def test_only_closes_up_to_the_day_count(self):
        days, closes = series(4)
        for end in (100, 250, 380):
            self.assertEqual(
                reversal.replay(days, closes, end, "3mo", RULE, 365),
                reversal.replay(days[:end + 1], closes[:end + 1], end, "3mo", RULE, 365))

    def test_too_little_history_gives_no_label(self):
        days, closes = series(1, n=8)
        self.assertIsNone(label(days, closes))

    def test_weekend_bars_never_move_a_weekday_rule(self):
        days, closes = series(2, drift=0.002)
        for span in reversal.SPAN_DAYS:
            rule, back = reversal.rule_for("USDPHP=X", span)
            week = [i for i, t in enumerate(days) if not reversal._weekend(t)]
            last = week[-1]
            wild = [c * (1 if i in set(week) else 1.3) for i, c in enumerate(closes)]
            want = reversal.replay([days[i] for i in week], [closes[i] for i in week],
                                   len(week) - 1, span, rule, back)
            self.assertEqual(reversal.replay(days, wild, last, span, rule, back), want)

    def test_a_weekend_chart_still_shows_the_sell_price(self):
        days = [DAY * (i + 4) for i in range(419)]          # starts on a Monday
        closes = [50 * 1.002 ** i * (1 + 0.001 * (i % 2)) for i in range(len(days))]
        while not reversal._weekend(days[-1]):
            days, closes = days[:-1], closes[:-1]
        rows = [{"t": t, "c": c} for t, c in zip(days, closes)]
        read = reversal.read_for(rows[-90:], rows[:-90], "USDPHP=X", "3mo")
        self.assertEqual(read(closes[-90:]), "bullish")
        rule, back = reversal.rule_for("USDPHP=X", "3mo")
        point = reversal.replay(days, closes, len(days) - 1, "3mo", rule, back)["sellPoint"]
        self.assertAlmostEqual(flip.flips(closes[-90:], read)["down"]["price"] / point, 1, 2)

    def test_browser_twin_matches(self):
        cases = []
        rules = [RULE, reversal.Rule(4, 10, 1.3, 63, 3, 1.5), reversal.Rule(14, 4, 0, 200, 5, 3)]
        rules += list(reversal.RULES.values())
        for seed in range(12):
            days, closes = series(seed, drift=0.002 * (seed % 3 - 1))
            for rule in rules:
                got = label(days, closes, rule)
                cases.append({"days": days, "closes": closes, "label": got["label"],
                              "point": got.get("sellPoint", got.get("buyPoint")),
                              "rule": dict(rule._asdict(), window=90, lookback=365)})
        code = ("const R=require(%s);const c=JSON.parse(require('fs').readFileSync(0));"
                "for(const x of c){const g=R.replay(x.days,x.closes,x.rule);"
                "const p=g.sellPoint??g.buyPoint;"
                "if(g.label!==x.label||Math.abs(p/x.point-1)>1e-9)"
                "{console.log(JSON.stringify([g,x.label,x.point,x.rule]));process.exit(1)}}"
                % json.dumps(str(ROOT / "static/reversal.js")))
        run = subprocess.run(["node", "-e", code], input=json.dumps(cases),
                             text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertGreater(len({c["label"] for c in cases}), 1)


class RunDateTests(unittest.TestCase):
    def test_a_moved_start_day_does_not_date_a_new_run(self):
        """PEPPHP, 2026-12-28: the start day moved past a jump, an old low no
        longer reached the sell point, and the row said "since" that day."""
        import onset
        days, closes = series(0, n=560, drift=0.001, vol=0.012)
        days, closes = days[:472 + 1], closes[:472 + 1]
        rule, back = reversal.rule_for("ONDO:OUSG", "3mo")
        last = len(days) - 1
        now = reversal.replay(days, closes, last, "3mo", rule, back)
        before = reversal.replay(days, closes, last - 1, "3mo", rule, back)
        self.assertEqual(now["label"], "bullish")
        self.assertNotEqual(before["label"], "bullish")
        self.assertLess(now["changed"], days[last])     # nothing turned today
        run = onset.onset(days, closes, [0.0] * len(days),
                          judge=reversal.judge_for(days, "ONDO:OUSG"))
        self.assertLessEqual(run["since"], now["changed"])


class RuleTableTests(unittest.TestCase):
    def test_every_market_and_range_has_a_rule(self):
        self.assertEqual(set(reversal.RULES),
                         {(m, s) for m in ("pse", "ondo", "crypto", "usdphp", "dis", "zapr", "zaprphp", "cnyphp", "sgdphp", "wenphp",
                                                   "pgphp", "wen", "pg") for s in reversal.SPAN_DAYS})

    def test_markets(self):
        for symbol, want in (("PSE:GLO", "pse"), ("EDGE:GLO", "pse"), ("ONDO:OUSG", "ondo"),
                             ("BTC-USD", "crypto"), ("BTC-PHP", "crypto"), ("USDT-USD", None),
                             ("DIS", "dis"), ("ZAPR", "zapr"), ("ZAPRPHP", "zaprphp"), ("PHP=X", "usdphp"), ("USDPHP=X", "usdphp"), ("JPYPHP=X", None), ("CNYPHP=X", "cnyphp"), ("SGDPHP=X", "sgdphp"), ("WENPHP", "wenphp"), ("PGPHP", "pgphp"), ("WEN", "wen"), ("PG", "pg"), ("SGD=X", None), ("CNY=X", None), ("CNYJPY=X", None),
                             ("EURUSD=X", None), ("ZN=F", None), ("", None),
                             ("FUND:ALFM-USD", None), ("FUND:ALFM-GMAI-USD", None)):
            self.assertEqual(reversal.market_of(symbol), want, symbol)
        for symbol in ("DISPHP", "ONDO:DIS", "WBD", "PSE:DIS", "DIS-USD",
                       "WEN-USD", "ONDO:WEN", "PG-USD", "ONDO:PG", "ZMAYPHP", "ONDO:ZAPR", "ZMAY", "ZAPR.NE", "ZAPR-USD"):
            self.assertNotIn(reversal.market_of(symbol), ("dis", "zapr", "zaprphp", "wenphp", "pgphp", "wen", "pg"), symbol)


class LiveUseTests(unittest.TestCase):
    """The chart, the flip price and the table walk give one answer."""

    def payload(self, symbol, drift, seed=3):
        days, closes = series(seed, drift=drift, vol=0.012)
        rows = [{"t": t, "c": c} for t, c in zip(days, closes)]
        return {"points": rows[-63:], "historyTail": rows[:-63], "volumes": [1000.0] * 63,
                "source": "Binance", "type": "CRYPTOCURRENCY", "currency": "USD",
                "trend": __import__("trend").classify(closes[-63:]), "symbol": symbol}, days, closes

    def chart(self, symbol, payload, span="3mo"):
        import server
        with mock.patch.object(server, "cached", return_value=payload), \
             mock.patch("chart_route.pse_live.apply", side_effect=lambda out, symbol: out):
            return server.chart_data(symbol, span, "1d")

    def test_chart_table_and_flip_price_agree(self):
        seen = set()
        for symbol in ("PSE:GLO", "BTC-USD"):
            for seed, drift in ((3, 0.006), (3, -0.006), (5, 0.0)):
                data, days, closes = self.payload(symbol, drift, seed)
                rule, back = reversal.rule_for(symbol, "3mo")
                want = reversal.replay(days, closes, len(closes) - 1, "3mo", rule, back)
                out = self.chart(symbol, data)
                seen.add(want["label"])
                self.assertEqual(out["trend"]["label"], want["label"])
                judge = reversal.judge_for(days, symbol)
                self.assertEqual(judge(closes, [0] * len(closes),
                                       list(range(len(closes) - 63, len(closes))))["label"],
                                 want["label"])
                if want["label"] == "bullish":
                    edge = out["flip"]["down"]["price"]
                    self.assertLessEqual(edge, want["sellPoint"] * 1.0001)
                    for price, bull in ((edge * 1.001, True), (edge * 0.999, False)):
                        again = reversal.replay(days, closes[:-1] + [price], len(closes) - 1,
                                                "3mo", rule, back)
                        self.assertEqual(again["label"] == "bullish", bull)
        self.assertIn("bullish", seen)

    def test_every_label_gets_its_point(self):
        """Bullish and bearish points: right side, right order, and no turn
        on the next close short of them."""
        seen = set()
        for symbol in ("PSE:GLO", "ONDO:OUSG", "BTC-USD"):
            for span in reversal.SPAN_DAYS:
                rule, back = reversal.rule_for(symbol, span)
                for seed in range(8):
                    days, closes = series(seed, drift=0.003 * (seed % 3 - 1), vol=0.012)
                    last = len(closes) - 1
                    call = reversal.apply({"label": "neutral", "score": 0.0}, days, closes, symbol, span)
                    first = reversal.bisect_left(days, days[-1] - back * DAY)
                    found = reversal.ahead(call)
                    self.assertEqual(set(found), {"bullish", "bearish"} - {call["label"]})
                    for want, level in found.items():
                        seen.add((call["label"], want))
                        short = level["price"] * (0.98 if want == "bullish" else 1.02)
                        got = reversal.replay(days + [days[-1] + DAY], closes + [short], last + 1,
                                              span, rule, back, first)
                        if (short < closes[-1]) == (want == "bearish"):
                            self.assertNotEqual(got["label"], want, (symbol, span, seed))
                    if call["label"] == "bullish":
                        self.assertLessEqual(found["bearish"]["price"], call["reversal"]["sellPoint"])
                    else:
                        self.assertGreaterEqual(found["bullish"]["price"],
                                                call["reversal"]["buyPoint"] * 0.9999)
        self.assertEqual(seen, {("bullish", "bearish"), ("bearish", "bullish"),
                                ("neutral", "bullish"), ("neutral", "bearish")})

    def test_the_chart_ships_all_three_points(self):
        for drift in (0.006, -0.006, 0.0):
            data, _days, _closes = self.payload("BTC-USD", drift)
            out = self.chart("BTC-USD", data)
            self.assertEqual(out["levels"][out["trend"]["label"]], {"now": True})
            for name, level in out["levels"].items():
                self.assertTrue(level.get("now") or level["price"] > 0, name)
            if out["trend"]["label"] == "neutral":
                self.assertEqual(out["flip"]["down"]["price"], out["levels"]["bearish"]["price"])

    def test_other_assets_keep_the_shared_label(self):
        data, _days, _closes = self.payload("EURUSD=X", 0.006)
        call = data["trend"]
        self.assertIs(reversal.apply(call, [], [], "EURUSD=X", "3mo"), call)

    def test_a_point_without_a_close_does_not_crash_the_chart(self):
        data = {"points": [{"t": DAY, "c": 100.0}, {"t": 2 * DAY}], "volumes": [],
                "historyTail": [], "source": "TradingView", "type": "stock",
                "currency": "PHP", "trend": {"label": "neutral"}, "symbol": "PSE:GLO"}
        self.assertIsNone(self.chart("PSE:GLO", data, "1mo")["trend"])


if __name__ == "__main__":
    unittest.main()
