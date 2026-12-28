"""Focused checks for the two-basis Ondo span backtest."""

import ast
import json
import socket
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import adaptive_payoff as payoff
import ondo_spans_backtest as backtest


def pairs(nets_r, nets_pct=None):
    if nets_pct is None:
        nets_pct = [r * 10.0 for r in nets_r]
    return list(zip(nets_r, nets_pct))


class OndoSpanSummaryTests(unittest.TestCase):
    def test_proxy_results_carry_the_proxy_label(self):
        rows = pairs([0.2] * 30, [1.0] * 30)
        proxy = backtest.summarize_trades(
            rows, eligible_assets=4, basis=backtest.PROXY_BASIS)
        native = backtest.summarize_trades(
            rows, eligible_assets=4, basis=backtest.NATIVE_BASIS)
        self.assertEqual(proxy["basis"], "converted share-price proxy")
        self.assertTrue(proxy["converted_share_price_proxy"])
        self.assertEqual(proxy["status"], "tested")
        self.assertFalse(native["converted_share_price_proxy"])
        self.assertEqual(native["basis"], "native Ondo token prices")

    def test_native_short_history_cannot_run_with_reason(self):
        rows = pairs([3.0, 2.0, 1.0], [0.30, 0.20, 0.10])
        out = backtest.summarize_trades(
            rows, eligible_assets=2, traded_assets=3,
            basis=backtest.NATIVE_BASIS)
        self.assertEqual(out["status"], "cannot run")
        self.assertIn("fewer than 30", out["reason"])
        self.assertIn("native Ondo token prices", out["reason"])
        self.assertEqual(out["trade_count"], 3)
        self.assertEqual(out["win_rate"], 1.0)
        self.assertEqual(out["expectancy_R"], 2.0)
        self.assertEqual(out["mean_net_pct"], 20.0)

    def test_valid_trades_kept_when_cannot_run(self):
        rows = pairs([3.0, 2.0, 1.0], [0.30, 0.20, 0.10])
        out = backtest.summarize_trades(
            rows, eligible_assets=2, traded_assets=3,
            basis=backtest.NATIVE_BASIS)
        valid = out["valid_trades"]
        self.assertEqual(valid["n"], 3)
        self.assertEqual(valid["trade_count"], 3)
        self.assertEqual(valid["wins"], 3)
        self.assertEqual(valid["payoff"], None)
        self.assertEqual(valid["mean_net_pct"], 20.0)
        self.assertEqual(valid["eligible_assets"], 2)
        self.assertEqual(valid["traded_assets"], 3)
        self.assertNotIn('"-"', json.dumps(out))

    def test_cost_is_subtracted_from_net_pct(self):
        self.assertEqual(backtest.trade_net_pct(100.0, 100.0, 0.002), -0.002)
        self.assertAlmostEqual(
            backtest.trade_net_pct(100.0, 110.0, 0.002), 0.098, places=12)
        self.assertIsNone(backtest.trade_net_pct(0.0, 100.0, 0.002))
        self.assertEqual(backtest.COST, payoff.COST["ondo"])

    def test_zero_trade_case_has_no_dashes(self):
        out = backtest.summarize_trades(
            [], eligible_assets=0, basis=backtest.NATIVE_BASIS,
            short_reason="cannot run: no native series has 1385 bars")
        self.assertEqual(out["status"], "cannot run")
        self.assertEqual(out["trade_count"], 0)
        for key in ("win_rate", "payoff", "profit_factor",
                    "mean_net_pct", "expectancy_R"):
            self.assertIsNone(out[key])
        self.assertEqual(out["valid_trades"]["n"], 0)
        self.assertNotIn('"-"', json.dumps(out))

    def test_win_rate_payoff_profit_factor_and_expectancy_math(self):
        rows = pairs(
            [3.0, 1.0, 1.0, -1.0],
            [0.30, 0.10, 0.10, -0.10])
        out = backtest.summarize_trades(rows, basis=backtest.PROXY_BASIS)
        self.assertEqual(out["status"], "cannot run")
        self.assertEqual(out["win_rate"], 0.75)
        self.assertEqual(out["payoff"], 1.6667)
        self.assertEqual(out["profit_factor"], 5.0)
        self.assertEqual(out["expectancy_R"], 1.0)
        self.assertEqual(out["mean_net_pct"], 10.0)

    def test_eligible_asset_count_and_span_length_rule(self):
        self.assertEqual(backtest.span_needs("3mo"), 98)
        self.assertEqual(backtest.span_needs("2y"), 589)
        self.assertEqual(backtest.span_needs("5y"), 1385)
        self.assertFalse(backtest.has_enough_bars("5y", 1384))
        self.assertTrue(backtest.has_enough_bars("5y", 1385))
        out = backtest.summarize_trades(
            pairs([1.0] * 30), eligible_assets=17, traded_assets=9)
        self.assertEqual(out["eligible_assets"], 17)
        self.assertEqual(out["traded_assets"], 9)

    def test_frozen_trade_logic_is_imported_not_copied(self):
        source = Path(backtest.__file__).read_text(encoding="utf-8")
        roots = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertNotIn("trend", roots)
        self.assertNotIn("trend_v1", roots)
        closes = [100.0 * (1.0 + 0.001 * i) for i in range(110)]
        opens = closes[:]
        stamps = [1700000000 + i * 86400 for i in range(110)]
        fake = [{"net_r": 1.23, "reason": "label", "stamp": stamps[99]}]
        with mock.patch.object(payoff, "_pse_label_trades",
                               return_value=fake) as call:
            symbol, kind, length, spans = backtest._series_trades(
                "TEST", "proxy", opens, closes, stamps)
        self.assertEqual(symbol, "TEST")
        self.assertEqual(kind, "proxy")
        self.assertEqual(length, 110)
        call.assert_called_once_with(
            closes, opens, stamps, payoff.PLANS["3mo"], payoff.COST["ondo"],
            spec=payoff.ONDO_3MO)
        self.assertEqual(spans["3mo"][0][0], 1.23)
        self.assertEqual(spans["3mo"][0][1], 1.23)
        self.assertEqual(spans["2y"], [])
        self.assertEqual(spans["5y"], [])

    def test_no_network_imports_or_calls(self):
        source = Path(backtest.__file__).read_text(encoding="utf-8")
        forbidden = {"urllib", "http", "socket", "requests", "ssl", "ftplib"}
        roots = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertTrue(roots.isdisjoint(forbidden))
        with mock.patch.object(socket, "socket", side_effect=AssertionError("socket")), \
                mock.patch.object(urllib.request, "urlopen",
                                  side_effect=AssertionError("urlopen")):
            out = backtest.summarize_trades(pairs([1.0] * 30))
            self.assertEqual(out["trade_count"], 30)
            self.assertAlmostEqual(
                backtest.trade_net_pct(100.0, 105.0), 0.048, places=12)
            self.assertEqual(backtest.span_needs("2y"), 589)

    def test_report_path_is_its_own_new_file(self):
        self.assertEqual(backtest.REPORT.name, "ondo-spans-backtest.json")
        self.assertEqual(backtest.SPANS, ("3mo", "2y", "5y"))
        self.assertEqual(backtest.MIN_TRADES, 30)

    def test_bases_are_separate_and_complete(self):
        closes = [100.0 * (1.0 + 0.001 * i) for i in range(110)]
        stamps = [1700000000 + i * 86400 for i in range(110)]
        native = [("SHORT", "native", closes, closes, stamps)]
        proxy = [("SHORT", "proxy", closes, closes, stamps)]
        with mock.patch.object(backtest.os, "cpu_count", return_value=1):
            report = backtest.build_report(
                native_series=native, proxy_series=proxy,
                native_meta={"cached_series": 1}, proxy_meta={})
        self.assertIn("native", report["bases"])
        self.assertIn("converted_share_price_proxy", report["bases"])
        for name, section in report["bases"].items():
            self.assertEqual(section["converted_share_price_proxy"],
                             name == "converted_share_price_proxy")
            for span in backtest.SPANS:
                stats = section["spans"][span]
                self.assertEqual(stats["status"], "cannot run")
                self.assertIsInstance(stats["reason"], str)
                for key in ("win_rate", "payoff", "profit_factor",
                            "mean_net_pct", "expectancy_R"):
                    self.assertIn(key, stats)
                self.assertEqual(stats["eligible_assets"],
                                 1 if span == "3mo" else 0)
        self.assertNotIn('"-"', json.dumps(report))

    def test_worker_unpacks_job_tuple(self):
        closes = [100.0 * (1.0 + 0.001 * i) for i in range(110)]
        stamps = [1700000000 + i * 86400 for i in range(110)]
        job = ("TEST", "proxy", closes, closes, stamps)
        fake = [{"net_r": 1.23, "reason": "label", "stamp": stamps[99]}]
        with mock.patch.object(payoff, "_pse_label_trades", return_value=fake):
            symbol, kind, length, spans = backtest._series_trades_job(job)
        self.assertEqual((symbol, kind, length), ("TEST", "proxy", 110))
        self.assertEqual(spans["3mo"][0][0], 1.23)


if __name__ == "__main__":
    unittest.main()
