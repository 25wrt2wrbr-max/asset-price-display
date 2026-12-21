"""Peso cash rates: the BSP policy rate and short government bill yields.

What it shows, and why from here
--------------------------------
The rates strip on the morning desk is the yardstick every peso holding is
measured against: what cash earns. Two numbers answer that:

* the **BSP policy rate** (target reverse repurchase rate), and
* the **yields on short government bills** -- 1 month, 3 months, 6 months,
  1 year.

The BSP's statistics pages are blocked for automated requests. The policy rate
is discovered from the latest matching article linked on PNA's homepage and
parsed from the article text and publication date. TradingView is a dated
fallback for the policy rate and remains the source for `TVC:PH01MY`,
`TVC:PH03MY`, `TVC:PH06MY`, and `TVC:PH01Y` bill yields.

The bill numbers are **market yields**, what the bills trade at -- not the
Treasury's auction results. The strip says so in words.

Nothing here touches `trend.classify`, and nothing is labelled bullish or
bearish: these are levels, shown as levels. The symbols are deliberately not
in `tv.BONDS`, so they never become rows in the recent table.

A tenor that did not arrive is left out (never printed as 0); if nothing
arrived at all the fetch raises `pse.PseError`, an outage, and `S.cached`
serves the last saved copy stamped as such.
"""

from __future__ import annotations

import datetime as dt
from html.parser import HTMLParser
import html
import re
import urllib.parse
from zoneinfo import ZoneInfo

import faults
import pse

import server as S

POLICY = "ECONOMICS:PHINTR"
PNA_HOME = "https://www.pna.gov.ph/"
PNA_SOURCE = "Philippine News Agency"
BILLS = (
    ("TVC:PH01MY", "1 month"),
    ("TVC:PH03MY", "3 months"),
    ("TVC:PH06MY", "6 months"),
    ("TVC:PH01Y", "1 year"),
)
SYMBOLS = (POLICY,) + tuple(symbol for symbol, _tenor in BILLS)

KEY = "phrates:v2"          # v2 added cashHistory
TTL = 3600               # bills move once a day; the policy rate a few times a year
POLICY_KEY = "phrates:policy:v2"
POLICY_TTL = 240          # expire before the page's five-minute poll
BARS = 130               # ~6 months of daily bills (the beat-cash line looks
                         # up the yield on a chart's first day); years of policy
CASH = "TVC:PH03MY"      # the bill the "against cash" line compares with
CHANGE_BARS = 5          # "this week": the yield 5 trading days back
STILL_BARS = 3           # a yield unchanged this many bars says when it last moved

_MANILA = ZoneInfo("Asia/Manila")


def _day(stamp) -> str:
    """A bar stamp as its Manila date. Daily bills are stamped 22:00 UTC (6 am
    Manila, the trading day they belong to); policy bars 00:00 UTC on the day."""
    return dt.datetime.fromtimestamp(int(stamp), _MANILA).date().isoformat()


def _round(value: float) -> float:
    return round(float(value), 3)


def _since(rows: list) -> int:
    """Index of the first bar of the trailing run of equal closes."""
    i = len(rows) - 1
    while i > 0 and rows[i - 1][4] == rows[-1][4]:
        i -= 1
    return i


def policy_row(rows: list) -> dict | None:
    """{rate, since, previous} from the policy series, or None if empty."""
    rows = [r for r in rows or [] if len(r) >= 5 and r[4] is not None]
    if not rows:
        return None
    start = _since(rows)
    return {
        "rate": _round(rows[-1][4]),
        "since": _day(rows[start][0]),
        "previous": _round(rows[start - 1][4]) if start > 0 else None,
    }


def bill_row(symbol: str, tenor: str, rows: list) -> dict | None:
    """{symbol, tenor, yield, asOf, unchangedSince, changeWeek} or None."""
    rows = [r for r in rows or [] if len(r) >= 5 and r[4] is not None]
    if not rows:
        return None
    start = _since(rows)
    still = len(rows) - start            # bars the yield has sat at this level
    back = rows[-1 - CHANGE_BARS] if len(rows) > CHANGE_BARS else None
    return {
        "symbol": symbol,
        "tenor": tenor,
        "yield": _round(rows[-1][4]),
        "asOf": _day(rows[-1][0]),
        # A thin tenor can be carried forward for days with the same print;
        # then the honest date is when it last moved, not today.
        "unchangedSince": _day(rows[start][0]) if still >= STILL_BARS and start > 0 else None,
        "changeWeek": _round(rows[-1][4] - back[4]) if back else None,
    }


def build(bars: dict) -> dict:
    """The strip's payload from `{symbol: rows}` (rows `[t, o, h, l, c, ...]`).
    Raises `pse.PseError` when no series arrived at all -- an outage."""
    policy = policy_row(bars.get(POLICY) or [])
    bills = [row for row in (bill_row(symbol, tenor, bars.get(symbol) or [])
                             for symbol, tenor in BILLS) if row]
    if policy is None and not bills:
        raise pse.PseError("no peso rate series arrived from TradingView")
    return {
        "policy": policy,
        "bills": bills,
        # [day, yield] for the 3-month bill, oldest first: what cash earned
        # from any start day, for the chart's "against cash" line.
        "cashHistory": [[_day(r[0]), _round(r[4])] for r in bars.get(CASH) or []
                        if len(r) >= 5 and r[4] is not None],
        "missing": [symbol for symbol in SYMBOLS if not bars.get(symbol)],
        "source": "TradingView",
        "fetchedAt": int(dt.datetime.now(dt.timezone.utc).timestamp()),
    }


def produce() -> dict:
    payload = build(pse.history_many(list(SYMBOLS), count=BARS))
    if payload["policy"] is None:
        previous = saved()
        if previous and previous.get("policy"):
            payload["policy"] = previous["policy"]
    return payload


def produce_policy() -> dict:
    """Discover the latest BSP-rate story from PNA, with a dated TV fallback."""
    try:
        policy = pna_policy()
    except Exception as exc:
        faults.note("phrates PNA policy refresh", exc)
    else:
        previous = saved()
        old = (previous or {}).get("policy") or {}
        if old.get("rate") != policy["rate"]:
            policy["previous"] = old.get("rate")
        elif old.get("rate") == policy["rate"]:
            policy["since"] = old.get("since") or policy["since"]
            policy["previous"] = old.get("previous")
        return {"policy": policy}

    # TradingView remains a fallback only. Keep its last bar date beside the
    # value so readers can see how old its underlying policy observation is.
    rows = pse.history_many([POLICY], count=BARS).get(POLICY) or []
    policy = policy_row(rows)
    if policy is None:
        raise pse.PseError("PNA and TradingView policy sources did not answer")
    valid = [row for row in rows if len(row) >= 5 and row[4] is not None]
    policy.update(source="TradingView fallback", asOf=_day(valid[-1][0]))
    previous = saved_policy() or {}
    previous_as_of = previous.get("asOf") or previous.get("since")
    if previous_as_of and previous_as_of >= policy["asOf"]:
        # A confirmed PNA decision remains the best-known rate after its story
        # leaves the homepage. An older TradingView bar must not roll it back.
        return {"policy": previous}
    return {"policy": policy}


class _PnaLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(" ".join(self._text).split())))
            self._href = None
            self._text = []


class _PnaText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        elif not self._skip:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _pna_text(markup: str) -> str:
    parser = _PnaText()
    parser.feed(markup)
    return " ".join(html.unescape(" ".join(parser.parts)).split())


def _pna_get(url: str) -> str:
    """Read a PNA page through the configured Moli browser."""
    status, body = S.moli_fallback(url)
    if status != 200:
        raise pse.PseError(f"PNA returned HTTP {status}: {url}")
    return body


def pna_policy() -> dict:
    """Find a BSP rate story on PNA's live home page and parse its article."""
    home = _pna_get(PNA_HOME)
    parser = _PnaLinks()
    parser.feed(home)
    candidates = []
    for href, title in parser.links:
        title = html.unescape(title)
        lowered = title.lower()
        if (href and href.startswith("/article/") and "bsp" in lowered
                and any(word in lowered for word in ("rate", "interest", "monetary"))):
            url = urllib.parse.urljoin(PNA_HOME, href)
            if urllib.parse.urlsplit(url).hostname == "www.pna.gov.ph" and url not in candidates:
                candidates.append(url)

    for url in candidates[:8]:
        text = _pna_text(_pna_get(url))
        rate_match = re.search(
            r"\btarget\s+(?:reverse\s+repurchase\s*(?:\(\s*rrp\s*\))?|rrp)"
            r"\s+rate\b.{0,180}?\b(?:to|at)\s+(\d+(?:\.\d+)?)\s*(?:percent|%)",
            text, re.IGNORECASE,
        )
        date_match = re.search(
            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
            r"[a-z]*\s+\d{1,2},\s+\d{4}\b",
            text, re.IGNORECASE,
        )
        if not rate_match or not date_match:
            continue
        published = None
        for date_format in ("%b %d, %Y", "%B %d, %Y"):
            try:
                published = dt.datetime.strptime(
                    date_match.group(0), date_format
                ).date()
                break
            except ValueError:
                continue
        if published is None:
            continue
        today = dt.datetime.now(_MANILA).date()
        if published > today:
            continue
        return {
            "rate": _round(float(rate_match.group(1))),
            "since": published.isoformat(),
            "asOf": published.isoformat(),
            "previous": None,
            "source": PNA_SOURCE,
            "sourceUrl": url,
        }
    raise pse.PseError("PNA home page had no parseable BSP policy-rate article")


def snapshot() -> dict:
    """Bills refresh hourly; the BSP policy rate is checked every five minutes."""
    payload = dict(S.cached(KEY, produce, TTL))
    try:
        policy = S.cached(POLICY_KEY, produce_policy, POLICY_TTL, max_stale=0)
    except Exception as exc:
        faults.note("phrates policy refresh", exc)
    else:
        payload["policy"] = policy.get("policy")
    return payload


def saved() -> dict | None:
    """The last saved snapshot from disk, without any network call."""
    stored = S.diskcache.load(KEY)
    return stored[1] if stored and isinstance(stored[1], dict) else None


def saved_policy() -> dict | None:
    """The newest policy-only save, falling back to the combined snapshot."""
    stored = S.diskcache.load(POLICY_KEY)
    if stored and isinstance(stored[1], dict) and stored[1].get("policy"):
        return stored[1]["policy"]
    return (saved() or {}).get("policy")
