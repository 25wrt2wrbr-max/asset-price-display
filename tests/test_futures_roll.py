import unittest

from futures_roll import switches


class FuturesRollTests(unittest.TestCase):
    def test_adjacent_unique_matches_only(self):
        series = dict(a=(1,), b=(2,), c=(3,), d=(4,), e=(5,))
        dated = {"old": dict(a=(1,), c=(3,), e=(5,)), "new": dict(b=(2,), c=(3,))}
        self.assertEqual(switches(series, dated), [{"day": "b", "from": "old", "to": "new"}])
