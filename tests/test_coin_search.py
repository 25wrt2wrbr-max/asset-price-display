"""BNB must stay findable in the search box (2026-12-04: "BNB is missing").

Yahoo's index answers "bnb" with BNB.BR, BNC, BNBX and an ETF, never BNB-USD,
so the coin is reachable only through the coin index (`crypto.search_coins`).
That index lived in memory only: a cold start that met a CoinGecko 429 had no
index, and BNB vanished. Now the last good index and pair list are kept on
disk, and the coin's CoinGecko id ("binancecoin") is matched too, so
"binance" and "binance coin" also find it.
"""
import os
import tempfile
import unittest
from unittest import mock

import crypto
import diskcache

INDEX = [
    {"symbol": "btc", "name": "Bitcoin", "market_cap_rank": 1, "id": "bitcoin"},
    {"symbol": "bnb", "name": "BNB", "market_cap_rank": 5, "id": "binancecoin"},
    {"symbol": "bnsol", "name": "Binance Staked SOL", "market_cap_rank": 90,
     "id": "binance-staked-sol"},
]
PAIRS = [{"symbol": "BTCUSDT"}, {"symbol": "BNBUSDT"}]


def wire(url):
    if url == crypto.COINGECKO_MARKETS:
        return INDEX
    if url == crypto.BINANCE_TICKER:
        return PAIRS
    raise AssertionError(url)


def down(url):
    raise crypto.CryptoError("HTTP 429")


class CoinSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"APD_CACHE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.cold()

    def cold(self):
        crypto._index_cache = (0.0, None)
        crypto._pairs_cache = (0.0, None)

    def symbols(self, query):
        return [row["symbol"] for row in crypto.search_coins(query)]

    def test_bnb_by_ticker(self):
        with mock.patch.object(crypto, "_get_json", wire):
            self.assertEqual(self.symbols("bnb")[0], "BNB-USD")

    def test_bnb_by_its_long_name(self):
        with mock.patch.object(crypto, "_get_json", wire):
            self.assertEqual(self.symbols("binance")[0], "BNB-USD")
            self.assertEqual(self.symbols("binance coin"), ["BNB-USD"])

    def test_cold_start_during_an_outage_reads_the_disk_copy(self):
        with mock.patch.object(crypto, "_get_json", wire):
            self.symbols("bnb")            # a good read, saved on disk
        self.cold()                        # a new process
        with mock.patch.object(crypto, "_get_json", down):
            self.assertEqual(self.symbols("bnb"), ["BNB-USD"])

    def test_no_copy_anywhere_is_still_no_rows_not_a_crash(self):
        with mock.patch.object(crypto, "_get_json", down):
            self.assertEqual(self.symbols("bnb"), [])
        self.assertIsNone(diskcache.load(crypto.INDEX_DISK_KEY))


if __name__ == "__main__":
    unittest.main()
