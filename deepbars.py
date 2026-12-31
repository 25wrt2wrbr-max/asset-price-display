"""Ten years of daily US bars, read once a day (2027-01-01).

The bullish lists for 6 months to 5 years need years of history behind the
window. Those old bars do not change from one scan to the next, so each name is
downloaded once a day, many names per browser run, and kept in its own file. The
scan's fresh year is laid over the end (`joined`), so a row still ends on the
newest price. The Ondo peso charts read the same bars for the days before a
token existed (`ohlc`), which saves one browser run per share.

A split changes every old close. `us_bars.merge` notices, answers None, and the
name is read again. Nothing here is ever shown as a price by itself.
"""

from __future__ import annotations

import json
import time

import diskcache
import faults
import us_bars

KEY = "yahoo:deep:v1:"
SPAN = "10y"
FRESH = 24 * 3600       # when the range job reads a name again
USABLE = 36 * 3600      # the oldest copy a reader may use
BATCH = 40              # ten years of one name is about 250 KB
FIELDS = ("o", "h", "l", "c")


def _parse(body: str, symbol: str) -> dict | None:
    chart = json.loads(body).get("chart") or {}
    result = (chart.get("result") or [None])[0]
    if not result:
        return None
    meta = result.get("meta") or {}
    if meta.get("symbol") != symbol:
        return None
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    out: dict = {"t": [], "o": [], "h": [], "l": [], "c": []}
    columns = {field: quote.get(name) or [] for field, name in
               zip(FIELDS, ("open", "high", "low", "close"))}
    for index, stamp in enumerate(result.get("timestamp") or []):
        closes = columns["c"]
        if stamp is None or index >= len(closes) or closes[index] is None:
            continue                        # a halt or a holiday
        out["t"].append(int(stamp))
        for field in FIELDS:
            column = columns[field]
            value = column[index] if index < len(column) else None
            out[field].append(None if value is None else round(float(value), 6))
    if not out["t"]:
        return None
    out["type"] = meta.get("instrumentType")
    out["currency"] = meta.get("currency")
    out["tz"] = meta.get("exchangeTimezoneName") or ""
    return out


def get(symbol: str, max_age: float = USABLE) -> dict | None:
    saved = diskcache.load(KEY + symbol)
    if not saved or time.time() - saved[0] > max_age or not isinstance(saved[1], dict):
        return None
    return saved[1]


def refresh(symbols, batch_get, url_for, force: bool = False) -> int:
    """Download the names with no copy from today. Answers how many landed."""
    wanted = [s for s in dict.fromkeys(symbols) if s and (force or get(s, FRESH) is None)]
    landed = 0
    for start in range(0, len(wanted), BATCH):
        chunk = wanted[start:start + BATCH]
        urls = {symbol: url_for(symbol, SPAN, "1d") for symbol in chunk}
        try:
            answers = batch_get(list(urls.values()))
        except Exception as exc:            # noqa: BLE001 - the next chunk may work
            faults.note("deep bars run", exc)
            continue
        for symbol, url in urls.items():
            status, body = answers.get(url, (0, ""))
            if status != 200:
                continue
            try:
                record = _parse(body, symbol)
            except (ValueError, TypeError, AttributeError) as exc:
                faults.note("deep bars parse", exc)
                continue
            if record:
                diskcache.store(KEY + symbol, record)
                landed += 1
    return landed


def joined(symbol: str, year) -> tuple | None:
    """`(stamps, closes, volumes)`: the old closes with the fresh `year` on top.
    None when there is no copy or the two do not fit."""
    record = get(symbol)
    if record is None:
        return None
    base = (record["t"], record["c"], [None] * len(record["t"]))
    return us_bars.merge(base, tuple(year[:3]), record.get("tz") or "")


def ohlc(ticker: str) -> list[dict] | None:
    """The share's daily bars in the shape `ondopeso` reads, or None."""
    record = get(ticker)
    if (record is None or record.get("currency") != "USD"
            or record.get("type") not in ("EQUITY", "ETF")):
        return None
    return [{"t": t, "c": c, "o": o, "h": h, "l": l} for t, c, o, h, l in
            zip(record["t"], record["c"], record["o"], record["h"], record["l"])]
