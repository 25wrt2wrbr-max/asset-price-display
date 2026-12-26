"""Ondo overnight price per share (ondo_quote): token price / shares per token,
read for the page's own asset only, overnight only, never a bar."""
import unittest
from unittest import mock

import server  # noqa: F401  (loads the modules in the order the app does)
import chart_route
import ondo_quote

SHELF = {"slugs": ["dison", "tslaon", "uberon", "brk.bon"], "portfolios": []}


def page(symbol="DISon", price="129.810500397051541752",
         shares="1.010066831424328193", session="overnight"):
    # Shaped like the live page: the data sits inside a JS string, so every
    # quote is escaped, and another token's block comes first.
    raw = (
        '{"symbol":"UBERon","initialStatistics":{"primaryMarket":{"price":"66.15",'
        '"sharesMultiplier":"1"}}}'
        '{"symbol":"%s","assetTradingStatus":{"isAssetTradeable":true,'
        '"currentSession":"%s","isOffhoursTradable":true}}'
        '{"symbol":"%s","initialStatistics":{"primaryMarket":{"price":"%s","open":"128.1",'
        '"sharesMultiplier":"%s"},"underlyingMarket":{"open":"127"}}}'
        % (symbol, session, symbol, price, shares))
    return raw.replace('"', '\\"')


class ParseTests(unittest.TestCase):
    def test_reads_its_own_asset_not_the_other_one(self):
        got = ondo_quote.parse(page(), "dison")
        self.assertEqual(got["token"], "DISon")
        self.assertAlmostEqual(got["tokenPrice"], 129.8105, places=4)
        self.assertAlmostEqual(got["sharesPerToken"], 1.010066831, places=8)
        self.assertEqual(got["session"], "overnight")

    def test_missing_asset_is_none(self):
        self.assertIsNone(ondo_quote.parse(page(), "tslaon"))

    def test_reads_current_asset_page_market_block(self):
        text = page().replace(r'\"DISon\",\"initialStatistics\"',
                              r'\"DISon\",\"assetMarket\":{\"market\":\"US\"},\"initialStatistics\"')
        self.assertEqual(ondo_quote.parse(text, "dison")["sharesPerToken"], 1.010066831424328193)

    def test_slug_for(self):
        self.assertEqual(ondo_quote.slug_for("DIS", SHELF), "dison")
        self.assertEqual(ondo_quote.slug_for("BRK-B", SHELF), "brk.bon")
        self.assertIsNone(ondo_quote.slug_for("AAPL", SHELF))


class OvernightTests(unittest.TestCase):
    def setUp(self):
        ondo_quote.reset()
        self.shelf = mock.patch.object(ondo_quote.ondolist, "shelf", return_value=SHELF)
        self.shelf.start()

    def tearDown(self):
        self.shelf.stop()
        ondo_quote.reset()

    def test_token_is_not_a_share(self):
        with mock.patch.object(ondo_quote, "_fetch", return_value=page()):
            got = ondo_quote.overnight("DIS", 128.0, now=1000)
        # 129.8105 a token / 1.010067 shares per token
        self.assertAlmostEqual(got["price"], 129.810500397 / 1.010066831, places=6)
        self.assertAlmostEqual(got["price"], 128.517, places=2)
        self.assertEqual(got["token"], "DISon")

    def test_not_overnight_is_none(self):
        with mock.patch.object(ondo_quote, "_fetch", return_value=page(session="regular")):
            self.assertIsNone(ondo_quote.overnight("DIS", 128.0, now=1000))

    def test_failed_read_is_none_and_kept_for_a_minute(self):
        boom = mock.Mock(side_effect=OSError("down"))
        with mock.patch.object(ondo_quote, "_fetch", boom):
            self.assertIsNone(ondo_quote.overnight("DIS", 128.0, now=1000))
            self.assertIsNone(ondo_quote.overnight("DIS", 128.0, now=1030))
        self.assertEqual(boom.call_count, 1)

    def test_far_from_the_close_is_refused(self):
        with mock.patch.object(ondo_quote, "_fetch", return_value=page()):
            self.assertIsNone(ondo_quote.overnight("DIS", 90.0, now=1000))

    def test_not_listed_is_none_without_a_read(self):
        fetch = mock.Mock()
        with mock.patch.object(ondo_quote, "_fetch", fetch):
            self.assertIsNone(ondo_quote.overnight("AAPL", 200.0, now=1000))
        fetch.assert_not_called()



if __name__ == "__main__":
    unittest.main()
