"""Peso cash rates strip: policy change date, bill freshness, outages."""
import unittest
from unittest import mock

import server  # noqa: F401  (loads first)
import deskpack
import memo
import phrates
import pse

DAY = 86400
# Daily bill bars stamped 22:00 UTC = 06:00 Manila the next day.
T0 = 1795039200        # 2026-11-19 06:00 Manila


def bars(closes, start=T0, step=DAY):
    return [[start + i * step, c, c, c, c] for i, c in enumerate(closes)]


POLICY_BARS = [[1787788800, 5.0, 5.0, 5.0, 5.0],   # 2026-08-27 00:00 UTC
               [1792627200, 5.5, 5.5, 5.5, 5.5]]   # 2026-10-22 00:00 UTC


class BuildTests(unittest.TestCase):
    def test_policy_since_is_the_change_bar_in_manila(self):
        row = phrates.policy_row(POLICY_BARS)
        self.assertEqual(row, {"rate": 5.5, "since": "2026-10-22", "previous": 5.0})

    def test_policy_unchanged_bars_keep_the_first_date(self):
        rows = POLICY_BARS + [[1792627200 + 30 * DAY, 5.5, 5.5, 5.5, 5.5]]
        self.assertEqual(phrates.policy_row(rows)["since"], "2026-10-22")

    def test_bill_moves_and_week_change(self):
        row = phrates.bill_row("TVC:PH03MY", "3 months",
                               bars([6.40, 6.38, 6.39, 6.38, 6.53, 6.54, 6.58]))
        self.assertEqual(row["yield"], 6.58)
        self.assertEqual(row["asOf"], "2026-11-25")
        self.assertIsNone(row["unchangedSince"])
        self.assertAlmostEqual(row["changeWeek"], 6.58 - 6.38, places=3)

    def test_bill_carried_forward_says_when_it_last_moved(self):
        row = phrates.bill_row("TVC:PH01Y", "1 year", bars([6.8, 6.9, 6.92, 6.92, 6.92]))
        self.assertEqual(row["unchangedSince"], "2026-11-21")

    def test_missing_tenor_is_left_out_not_zero(self):
        out = phrates.build({phrates.POLICY: POLICY_BARS,
                             "TVC:PH03MY": bars([6.5, 6.52])})
        self.assertEqual([b["tenor"] for b in out["bills"]], ["3 months"])
        self.assertIn("TVC:PH01Y", out["missing"])
        self.assertNotIn(phrates.POLICY, out["missing"])

    def test_cash_history_is_the_3_month_bill_by_manila_day(self):
        out = phrates.build({"TVC:PH03MY": bars([6.4, 6.5])})
        self.assertEqual(out["cashHistory"], [["2026-11-19", 6.4], ["2026-11-20", 6.5]])
        self.assertEqual(phrates.build({phrates.POLICY: POLICY_BARS})["cashHistory"], [])

    def test_nothing_arrived_is_an_outage(self):
        with self.assertRaises(pse.PseError):
            phrates.build({})


class PnaPolicyTests(unittest.TestCase):
    def test_homepage_discovery_reads_rate_and_publication_date_from_article(self):
        home = """
        <a href="/article/not-relevant">BSP coverage</a>
        <a href="/article/bsp-rates-update">BSP hikes interest rates anew</a>
        """
        article = """
        <html><body><h1>BSP hikes interest rates anew</h1>
        <time>Dec 17, 2026</time>
        <p>The latest hike brings the target reverse repurchase (RRP) rate
        to 5.75 percent.</p></body></html>
        """
        with mock.patch.object(phrates.S, "moli_fallback",
                               side_effect=[(200, home), (200, article)]) as fetch:
            out = phrates.pna_policy()
        self.assertEqual(out["rate"], 5.75)
        self.assertEqual(out["since"], "2026-12-17")
        self.assertEqual(out["asOf"], "2026-12-17")
        self.assertEqual(out["source"], "Philippine News Agency")
        self.assertEqual(out["sourceUrl"],
                         "https://www.pna.gov.ph/article/bsp-rates-update")
        self.assertEqual(fetch.call_count, 2)

    def test_homepage_requires_policy_wording_and_parseable_rate(self):
        home = '<a href="/article/bsp-no-rate">BSP meeting</a>'
        article = "<p>BSP policy remains unchanged.</p>"
        with mock.patch.object(phrates.S, "moli_fallback",
                               side_effect=[(200, home), (200, article)]):
            with self.assertRaises(pse.PseError):
                phrates.pna_policy()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        server._cache.pop(phrates.KEY, None)
        server._flights.pop(phrates.KEY, None)
        server._cache.pop(phrates.POLICY_KEY, None)
        server._flights.pop(phrates.POLICY_KEY, None)

    tearDown = setUp

    def test_policy_refresh_does_not_wait_for_or_refresh_hourly_bill_cache(self):
        old = phrates.build({phrates.POLICY: POLICY_BARS,
                             "TVC:PH03MY": bars([6.5, 6.52])})
        changed_policy = {
            "rate": 5.75, "since": "2026-12-17", "asOf": "2026-12-17",
            "previous": None, "source": "Philippine News Agency",
        }
        cache_calls = []

        def cached(key, produce, ttl, **kwargs):
            cache_calls.append((key, ttl, kwargs))
            if key == phrates.KEY:
                return old
            return produce()

        with mock.patch.object(server, "cached", side_effect=cached), \
                mock.patch.object(phrates, "pna_policy",
                                  return_value=changed_policy), \
                mock.patch.object(phrates, "saved",
                                  return_value={"policy": {"rate": 5.5}}):
            out = phrates.snapshot()

        self.assertEqual(out["policy"]["rate"], 5.75)
        self.assertEqual(out["policy"]["previous"], 5.5)
        self.assertEqual(out["policy"]["source"], "Philippine News Agency")
        self.assertEqual(out["bills"], old["bills"])
        self.assertEqual(cache_calls, [(phrates.KEY, phrates.TTL, {}),
                                       (phrates.POLICY_KEY, phrates.POLICY_TTL,
                                         {"max_stale": 0})])

    def test_pna_outage_falls_back_to_dated_tradingview_policy(self):
        with mock.patch.object(phrates, "pna_policy",
                               side_effect=pse.PseError("PNA down")), \
                mock.patch.object(pse, "history_many",
                                  return_value={phrates.POLICY: POLICY_BARS}):
            out = phrates.produce_policy()["policy"]
        self.assertEqual(out["rate"], 5.5)
        self.assertEqual(out["source"], "TradingView fallback")
        self.assertEqual(out["asOf"], "2026-10-22")

    def test_pna_outage_keeps_a_newer_confirmed_decision(self):
        confirmed = {
            "rate": 5.75, "since": "2026-12-17", "asOf": "2026-12-17",
            "source": "Philippine News Agency",
        }
        with mock.patch.object(phrates, "pna_policy",
                               side_effect=pse.PseError("PNA down")), \
                mock.patch.object(pse, "history_many",
                                  return_value={phrates.POLICY: POLICY_BARS}), \
                mock.patch.object(phrates, "saved_policy", return_value=confirmed):
            out = phrates.produce_policy()["policy"]
        self.assertEqual(out, confirmed)

    def test_bill_only_refresh_preserves_the_last_known_policy(self):
        previous = {"policy": {"rate": 5.5, "since": "2026-10-22"}}
        with mock.patch.object(pse, "history_many",
                               return_value={"TVC:PH03MY": bars([6.5, 6.52])}), \
                mock.patch.object(phrates, "saved", return_value=previous):
            out = phrates.produce()
        self.assertEqual(out["policy"], previous["policy"])
        self.assertEqual(out["bills"][0]["yield"], 6.52)

    def test_outage_serves_the_saved_copy(self):
        good = phrates.build({phrates.POLICY: POLICY_BARS})
        server.diskcache.store(phrates.KEY, good)
        # The memo answers from the saved copy at once and refreshes behind
        # it; the refresh is stubbed so no browser starts during the test.
        with mock.patch.object(phrates, "pna_policy",
                               side_effect=pse.PseError("PNA down")), \
                mock.patch.object(pse, "history_many", return_value={}), \
                mock.patch.object(memo, "_revalidate_worker"):
            out = phrates.snapshot()
        self.assertEqual(out["policy"]["rate"], 5.5)
        self.assertTrue(out.get("cached"))

    def test_outage_with_no_saved_copy_is_an_error_not_zeros(self):
        server.diskcache.store(phrates.KEY, None)
        with mock.patch.object(phrates, "pna_policy",
                               side_effect=pse.PseError("PNA down")), \
                mock.patch.object(pse, "history_many", return_value={}):
            with self.assertRaises(pse.PseError):
                phrates.snapshot()

    def test_digest_reads_the_same_saved_copy(self):
        server.diskcache.store(phrates.KEY, phrates.build({phrates.POLICY: POLICY_BARS}))
        bsp = deskpack.bsp_policy()
        self.assertEqual(bsp["rrp"], "5.50%")
        self.assertEqual(bsp["since"], "2026-10-22")
        self.assertEqual(deskpack.btr_auctions(), [])


if __name__ == "__main__":
    unittest.main()
