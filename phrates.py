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


def _policy_date(policy: dict | None) -> str:
    if not isinstance(policy, dict):
        return ""
    return str(policy.get("asOf") or policy.get("since") or "")


def _shipped_policy() -> dict:
    """Last known policy from either cache key, preferring the newer date."""
    combined = (saved() or {}).get("policy") or {}
    policy_only = saved_policy() or {}
    if not isinstance(combined, dict):
        combined = {}
    if not isinstance(policy_only, dict):
        policy_only = {}
    if policy_only and _policy_date(policy_only) > _policy_date(combined):
        return policy_only
    return combined or policy_only


def produce() -> dict:
    payload = build(pse.history_many(list(SYMBOLS), count=BARS))
    previous = _shipped_policy()
    if previous and (payload["policy"] is None
                     or _policy_date(previous) > _policy_date(payload["policy"])):
        payload["policy"] = previous
    return payload


def produce_policy() -> dict:
    """Discover the latest BSP-rate story from PNA, with a dated TV fallback."""
    try:
        policy = pna_policy()
    except Exception as exc:
        faults.note("phrates PNA policy refresh", exc)
    else:
        old = _shipped_policy()
        if old:
            old_date, new_date = _policy_date(old), policy["asOf"]
            if old_date and new_date and new_date < old_date:
                # Never roll a newer confirmed decision back to an older story.
                return {"policy": old}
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


_MONTH_DATE = re.compile(
    r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?)"
    r"\s+(\d{1,2}),\s+(\d{4})\b",
    re.IGNORECASE,
)


def _parse_month_date(text: str) -> dt.date | None:
    match = _MONTH_DATE.search(text or "")
    if not match:
        return None
    month = match.group(1).rstrip(".")[:3].title()
    try:
        return dt.datetime.strptime(
            f"{month} {match.group(2)}, {match.group(3)}", "%b %d, %Y"
        ).date()
    except ValueError:
        return None


def _published_date(markup: str, text: str) -> dt.date | None:
    for pattern in (
        r'<meta[^>]+(?:property|name)=["\']article:published_time["\'][^>]+content=["\'](\d{4}-\d{2}-\d{2})',
        r'<meta[^>]+content=["\'](\d{4}-\d{2}-\d{2})[^>]+(?:property|name)=["\']article:published_time["\']',
    ):
        match = re.search(pattern, markup, re.IGNORECASE)
        if match:
            try:
                return dt.date.fromisoformat(match.group(1))
            except ValueError:
                pass
    for match in re.finditer(r"<time\b([^>]*)>(.*?)</time>", markup, re.S | re.IGNORECASE):
        attrs, inner = match.group(1), match.group(2)
        iso = re.search(r'datetime=["\'](\d{4}-\d{2}-\d{2})', attrs, re.IGNORECASE)
        if iso:
            try:
                return dt.date.fromisoformat(iso.group(1))
            except ValueError:
                pass
        inner_text = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        found = _parse_month_date(" ".join(inner_text.split()))
        if found:
            return found
    labelled = re.search(
        r"\b(?:Published|Updated|Date)\b[^A-Za-z0-9]{0,20}(.{0,60})",
        text, re.IGNORECASE,
    )
    if labelled:
        found = _parse_month_date(labelled.group(1))
        if found:
            return found
    return None


def pna_policy() -> dict:
    """Find the latest dated BSP rate story on PNA's live home page."""
    home = _pna_get(PNA_HOME)
    parser = _PnaLinks()
    parser.feed(home)
    candidates = []
    for href, title in parser.links:
        title = html.unescape(title)
        lowered = title.lower()
        if not href or not any(word in lowered for word in ("rate", "interest", "monetary")):
            continue
        if ("bsp" not in lowered and "bangko sentral" not in lowered
                and "monetary board" not in lowered):
            continue
        url = urllib.parse.urljoin(PNA_HOME, href)
        parts = urllib.parse.urlsplit(url)
        if (parts.hostname == "www.pna.gov.ph"
                and (parts.path.startswith("/article/") or parts.path.startswith("/articles/"))
                and url not in candidates):
            candidates.append(url)

    found = []
    for url in candidates[:8]:
        try:
            markup = _pna_get(url)
        except Exception as exc:
            faults.note("phrates PNA article", exc)
            continue
        text = _pna_text(markup)
        target = re.search(
            r"\btarget\s+(?:reverse\s+repurchase\s*(?:\(\s*rrp\s*\))?|rrp)\s+rate\b",
            text, re.IGNORECASE,
        )
        if not target:
            continue
        window = text[target.end():target.end() + 260]
        moves = list(re.finditer(
            r"\b(to|at)\s+(\d+(?:\.\d+)?)\s*(?:percent|%)", window, re.IGNORECASE))
        if not moves:
            continue
        chosen = moves[0]
        published = _published_date(markup, text)
        if published is None:
            continue
        today = dt.datetime.now(_MANILA).date()
        if published > today:
            continue
        found.append({
            "rate": _round(float(chosen.group(2))),
            "since": published.isoformat(),
            "asOf": published.isoformat(),
            "previous": None,
            "source": PNA_SOURCE,
            "sourceUrl": url,
        })
    if not found:
        raise pse.PseError("PNA home page had no parseable BSP policy-rate article")
    return max(found, key=lambda policy: policy["asOf"])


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
    """The newest saved policy from either key."""
    combined = (saved() or {}).get("policy")
    stored = S.diskcache.load(POLICY_KEY)
    policy_only = (stored[1].get("policy") if stored and isinstance(stored[1], dict)
                   else None)
    if isinstance(policy_only, dict) and isinstance(combined, dict):
        return policy_only if _policy_date(policy_only) >= _policy_date(combined) else combined
    return policy_only or combined
