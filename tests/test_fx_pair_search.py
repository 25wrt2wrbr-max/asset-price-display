"""A typed currency pair is offered as a search row even when Yahoo lists none."""

import unittest

import server


class PairSearch(unittest.TestCase):
    def syms(self, q):
        return [r["symbol"] for r in server.fx_search_extra(q)]

    def test_cross_spellings(self):
        for q in ("gelphp", "gel/php", "gel php", "gel-php", "gelphp=x", " GELPHP "):
            self.assertEqual(self.syms(q.lower()), ["GELPHP=X"], q)
        self.assertEqual(server.fx_search_extra("gelphp")[0]["name"], "GEL/PHP")

    def test_dollar_pair_uses_yahoo_spelling(self):
        self.assertEqual(self.syms("usdgel"), ["GEL=X"])
        self.assertEqual(server.fx_search_extra("usdgel")[0]["name"], "USD/GEL")

    def test_not_currencies(self):
        self.assertEqual(self.syms("applex"), [])
        self.assertEqual(self.syms("phpphp"), [])
        self.assertEqual(self.syms("gel"), [])

    def test_hand_list_kept(self):
        self.assertEqual(self.syms("krw"), ["KRWPHP=X"])


if __name__ == "__main__":
    unittest.main()
