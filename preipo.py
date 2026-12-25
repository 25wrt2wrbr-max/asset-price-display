"""Pre-IPO trading, put in front of a listing's short exchange history.

`ANT` (Anthropic, PBC) priced its IPO at $83.00 on 2026-11-18 and began Nasdaq
trading on 2026-11-19, so Yahoo's `3mo` chart holds a couple dozen bars and the
page says "one month" about a company the market had been pricing since
November 2025. `ANT_pre_IPO_price_history.csv` holds those dated equivalent
share prices in dollars, from Ventuals, Binance ANTHROPICUSDT / 18, Entropy and
Trade.xyz. They are already expressed in share-equivalent dollars, so they go
in front of the exchange bars without rescaling: the last one, $98.33 on
2026-11-18, meets Nasdaq's $97.17 open on 2026-11-19. The $83.00 IPO offer
price stays in the metadata as a reference, not as a scale factor.

When the CSV is missing, Entropy's `io:ANTH` perpetual is the fallback. It
quotes a market cap in billions, not a share price, so one factor rescales the
whole pre-listing stretch to close at the $83.00 IPO price on 2026-11-18,
keeping every move and ratio inside it. It is a level match, not a claim that
the perp and the stock agreed: on 2026-11-18 the perp implied $1.72T, 55%
above the price the deal cleared at, and the exchange bars open at $97.17 --
the first day's pop, which is what actually happened.

Business days only, on the New York calendar. Each pre-IPO bar is stamped at
09:30 local, the same moment the exchange bars carry, so the x-axis is uniform
across the join. Bars older than the requested range go into `historyTail`,
the same way Yahoo trims its own payload, so "1mo" does not draw a year.

Volumes are deliberately *not* carried. The pre-listing venues report no share
volume, so `barVolumes` keeps its alignment with the exchange bars alone; the
page's volume tag then finds no aligned series and stays quiet, which is the
honest reading of a spliced chart.

A failed read is not a verdict: any error leaves the chart exactly as Yahoo
gave it, and `faults.note` records why.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import faults
import market_days
import onset
import sourcestats

import server as S

API = "https://api.hyperliquid.xyz/info"
CACHE_PREFIX = "preipo:"
BARS_TTL = 6 * 3600          # a finished pre-listing bar never changes
HISTORY_DAYS = 1000          # far enough back for the 5y chart's own window
CSV_FILE = Path(__file__).resolve().parent / "ANT_pre_IPO_price_history.csv"
CSV_VENUES = frozenset({"ANT"})
# The first two reported anchors are sparse: assume each held flat until the
# next reported price. One bar per calendar day across the named stretches.
FLAT_SPANS = {
    "2025-11-25": "2025-11-30",
    "2025-12-01": "2025-12-31",
}
_csv_cache: tuple = (0, 0, "", [])

# One entry per listing whose exchange history is shorter than the market's
# interest in it. `ipoPrice` is the offer price the deal priced at, from the
# issuer's own release (anthropic.com, 2026-11-18); `firstSession` is the first
# day the ticker traded on the exchange, so the anchor is the bar before it.
MARKETS = {
    "ANT": {
        "market": "io:ANTH",
        "venue": "Entropy io:ANTH",
        "ipoPrice": 83.00,
        "firstSession": dt.date(2026, 11, 19),
    },
}


def ticker(symbol: str) -> str:
    """The mapped ticker for `symbol`, or "" when this module has no history
    for it. Plain exchange tickers only: `PSE:ANT` and `ANTPHP=X` are other
    instruments and must never pick up a US listing's pre-IPO bars."""
    name = (symbol or "").strip().upper()
    return name if name in MARKETS else ""


def is_preipo_symbol(symbol: str) -> bool:
    return bool(ticker(symbol))


def _now_ms() -> int:
    return int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)


def _fetch(market: str) -> list[dict]:
    """Every daily bar the market has, oldest first, as `{day, o, h, l, c}`."""
    end = _now_ms()
    start = end - int(dt.timedelta(days=HISTORY_DAYS).total_seconds() * 1000)
    body = json.dumps({"type": "candleSnapshot",
                       "req": {"coin": market, "interval": "1d",
                               "startTime": start, "endTime": end}}).encode()
    request = urllib.request.Request(
        API, data=body,
        headers={"Content-Type": "application/json",
                 "User-Agent": "asset-price-display"})
    try:
        with sourcestats.timed("Entropy"):
            with urllib.request.urlopen(request, timeout=20) as answer:
                payload = json.loads(answer.read().decode())
    except OSError as exc:            # a transport failure, not a verdict
        raise S.UpstreamError("Entropy: %s" % exc) from exc
    rows = []
    for candle in payload or []:
        try:
            rows.append({"day": dt.datetime.utcfromtimestamp(
                             float(candle["t"]) / 1000).date().isoformat(),
                         "o": float(candle["o"]), "h": float(candle["h"]),
                         "l": float(candle["l"]), "c": float(candle["c"])})
        except (KeyError, TypeError, ValueError):
            continue                   # a malformed candle is not a bar
    rows.sort(key=lambda row: row["day"])
    return rows


def bars(market: str) -> list[dict]:
    """`_fetch`, memoised and rescued from disk on an outage like any other
    series. Wrapped in a dict because a rescued copy is stamped with keys."""
    return S.cached(CACHE_PREFIX + market + ":1d",
                    lambda: {"rows": _fetch(market)},
                    ttl=BARS_TTL).get("rows") or []


def csv_rows(symbol: str) -> list[dict]:
    """`{day, c, source, quality}` from the local pre-IPO CSV, oldest first.

    `equivalent_price_usd` is already an equivalent share price in dollars, so
    nothing is rescaled here. A bad or missing file is a quiet failure, not a
    verdict about the listing. The read is cached by file signature.
    """
    name = ticker(symbol)
    if name not in CSV_VENUES:
        return []
    try:
        stat = CSV_FILE.stat()
        sig = (stat.st_mtime_ns, stat.st_size)
    except OSError as exc:
        faults.note("preipo csv", exc)
        return []
    global _csv_cache
    if _csv_cache[:3] == (*sig, str(CSV_FILE)):
        return list(_csv_cache[3])
    try:
        with CSV_FILE.open(newline="", encoding="utf-8") as handle:
            rows: dict[str, dict] = {}
            for item in csv.DictReader(handle):
                day = _day((item.get("date") or "").strip())
                try:
                    price = float(item["equivalent_price_usd"])
                except (KeyError, TypeError, ValueError):
                    continue
                if day is None or not price > 0:
                    continue
                rows[day.isoformat()] = {
                    "day": day.isoformat(), "c": price,
                    "source": (item.get("source") or "").strip(),
                    "quality": (item.get("quality") or "").strip(),
                }
    except (OSError, ValueError, csv.Error) as exc:
        faults.note("preipo csv", exc)
        return []
    ordered = []
    for day in sorted(rows):
        row = rows[day]
        end = FLAT_SPANS.get(day)
        if end:
            last = _day(end)
            current = _day(day)
            while current and last and current <= last:
                held = dict(row, day=current.isoformat(), flat=True,
                            quality="; ".join(filter(None,
                                                     [row["quality"], "held flat"])))
                ordered.append(held)
                current += dt.timedelta(days=1)
        else:
            ordered.append(row)
    _csv_cache = (*sig, str(CSV_FILE), ordered)
    return list(ordered)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/New_York")
    except Exception:                  # a payload with no usable timezone
        return ZoneInfo("America/New_York")


def _day(value) -> dt.date | None:
    """A bar's day from the stored ISO string (a date object would not survive
    the disk copy of the bars, so nothing here stores one)."""
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _stamp(day: dt.date, zone: ZoneInfo) -> int:
    """The bar's stamp: the exchange's 09:30 local, the same convention the
    exchange's own daily bars use, so the join does not kink the x-axis."""
    return int(dt.datetime(day.year, day.month, day.day, 9, 30,
                           tzinfo=zone).timestamp())


def _qualities(drawn: list[dict]) -> list[str]:
    return sorted({part.strip()
                   for r in drawn for part in (r.get("quality") or "").split("; ")
                   if part.strip()})


def csv_note(drawn: list[dict], before: str,
             in_pesos: bool = False) -> str:
    """The chart's honest source line for the CSV bars it draws, in dollars or pesos."""
    venues = sorted({r["source"] for r in drawn if r.get("source")})
    qualities = _qualities(drawn)
    ipo_price = MARKETS["ANT"]["ipoPrice"]
    price_desc = ("equivalent dollar share prices converted at each day's "
                  "USD/PHP rate" if in_pesos
                  else "equivalent share prices in dollars, no rescaling")
    bits = [f"{len(drawn)} pre-IPO bars before {before} from "
            f"{CSV_FILE.name} ({', '.join(venues)})", price_desc]
    if qualities:
        bits.append("; ".join(qualities))
    spans = [f"{start} to {end}" for start, end in FLAT_SPANS.items()
             if any(r["day"] == start for r in drawn)]
    if spans:
        bits.append(", ".join(spans) + " held flat at the reported price")
    bits.append(f"${ipo_price:.2f} IPO price for reference")
    return "; ".join(bits)


def extend(payload: dict, symbol: str, interval: str = "1d",
           span: str = "") -> dict:
    """`payload` with the ticker's pre-IPO bars in front of its own, or
    unchanged when there is nothing honest to add.

    The local CSV is the primary source: its prices are already equivalent
    share prices in dollars. Entropy's market-cap perp is only a fallback when
    the CSV cannot be read, rescaled to the IPO price as described above.
    Bars older than the requested range move into `historyTail`, the way
    Yahoo's own producer trims its payload.
    """
    spec = MARKETS.get(ticker(symbol))
    if not spec or interval != "1d" or not isinstance(payload, dict):
        return payload
    points = payload.get("points") or []
    if not points:
        return payload

    zone = _zone(payload.get("timezone"))
    try:
        first = dt.datetime.fromtimestamp(float(points[0]["t"]), zone).date()
    except (KeyError, TypeError, ValueError):
        faults.note("preipo join", ValueError("no usable first bar"))
        return payload

    rows = csv_rows(symbol)
    from_csv = bool(rows)
    if not from_csv:
        try:
            rows = bars(spec["market"])
        except Exception as exc:      # the chart is the product, history is extra
            faults.note("preipo bars", exc)
            return payload
    if not rows:
        return payload

    if from_csv:
        older = []
        for row in rows:
            day = _day(row.get("day"))
            price = row.get("c")
            if day is None or not isinstance(price, (int, float)) or not price > 0:
                continue
            if day < first:
                older.append((day, float(price)))
        factor = 1.0
        meta = {"source": CSV_FILE.name, "ipoPrice": spec["ipoPrice"]}
    else:
        anchor = None
        for row in rows:
            day = _day(row.get("day"))
            price = row.get("c")
            if day is None or not isinstance(price, (int, float)):
                continue
            if day < spec["firstSession"]:
                anchor = (day, float(price))
        if anchor is None or not anchor[1] > 0:
            faults.note("preipo anchor", ValueError("no bar before the first session"))
            return payload
        older = []
        for row in rows:
            day = _day(row.get("day"))
            price = row.get("c")
            if day is None or not isinstance(price, (int, float)):
                continue
            if day < first and market_days.nyse_open_day(day):
                older.append((day, float(price)))
        factor = spec["ipoPrice"] / anchor[1]
        meta = {"market": spec["market"], "venue": spec["venue"],
                "ipoPrice": spec["ipoPrice"], "factor": round(factor, 8),
                "anchor": anchor[0].isoformat(), "anchorClose": anchor[1]}
    if not older:
        return payload

    pre_points = [{"t": _stamp(day, zone), "c": price * factor}
                  for day, price in older]
    months = S.SPAN_MONTHS.get(span) if span else None
    draw_start = 0
    if months and interval == "1d":
        stamps = [p["t"] for p in pre_points] + [p["t"] for p in points]
        keep = onset.window_now(stamps, len(stamps) - 1, months=months)
        draw_start = keep[0]
    tail = [{"t": p["t"], "c": p["c"]} for p in pre_points[:draw_start]]
    drawn_older = older[draw_start:]
    out = dict(payload)
    out["points"] = pre_points[draw_start:] + points
    if tail:
        out["historyTail"] = tail + list(payload.get("historyTail") or [])
    out["preipo"] = dict(meta, bars=len(drawn_older),
                         tail=len(older) - len(drawn_older),
                         **{"from": (drawn_older[0][0].isoformat()
                                     if drawn_older else older[0][0].isoformat()),
                            "to": older[-1][0].isoformat()})
    if from_csv:
        by_day = {_day(r["day"]): r for r in rows}
        drawn_rows = [by_day[d] for d, _ in drawn_older if d in by_day]
        out["preipo"].update({
            "venues": sorted({r["source"] for r in drawn_rows if r["source"]}),
            "qualities": _qualities(drawn_rows),
            "note": csv_note(drawn_rows, first.isoformat()),
        })
    return out
