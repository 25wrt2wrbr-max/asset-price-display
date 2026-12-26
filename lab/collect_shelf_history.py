#!/usr/bin/env python3
"""Collect longer Yahoo daily bars for Ondo shelf stock and ETF tickers.

Yahoo is read through Moli (`server.moli_batch_get`), never plain HTTP.
Bars land in `research/ondo-shelf-yahoo-history.json.gz`, separate from
existing reports. Reruns skip symbols already saved. Tickers Yahoo cannot
spell are recorded with their HTTP status and never guessed.

No word about future prices enters a signal; the file holds historical bars
only. A fixed positive shares-per-token ratio cancels from returns.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import gzip
import json
import math
import pathlib
import time
import urllib.parse

import diskcache
import faults
import markets
import ondolist
import server

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEST = ROOT / "research" / "ondo-shelf-yahoo-history.json.gz"
BATCH = 20
RANGE = "10y"
INTERVAL = "1d"


def _url(ticker: str) -> str:
    quoted = urllib.parse.quote(ticker, safe="")
    return (f"https://{server.CHART_HOST}/v8/finance/chart/{quoted}"
            f"?range={RANGE}&interval={INTERVAL}")


def _parse(ticker: str, body: str):
    """Return aligned [stamp, open, close] rows, or None for an unusable answer."""
    try:
        chart = json.loads(body).get("chart") or {}
        result = (chart.get("result") or [None])[0]
        if not result:
            return None
        meta = result.get("meta") or {}
        if (meta.get("currency") != "USD" or meta.get("symbol") != ticker
                or meta.get("instrumentType") not in ("EQUITY", "ETF")):
            return None
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        stamps = result.get("timestamp") or []
        opens = quote.get("open") or []
        closes = quote.get("close") or []
        out = []
        for stamp, opening, close in zip(stamps, opens, closes):
            if (close is None or not isinstance(stamp, (int, float))
                    or not isinstance(close, (int, float))
                    or opening is None or not isinstance(opening, (int, float))):
                continue
            if not (math.isfinite(close) and math.isfinite(opening)
                    and close > 0 and opening > 0):
                continue
            out.append([int(stamp), round(opening, 6), round(close, 6)])
        out.sort(key=lambda row: row[0])
        return out or None
    except (ValueError, TypeError, KeyError):
        return None


def _load() -> dict:
    if not DEST.exists():
        return {}
    with gzip.open(DEST, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def _save(payload: dict) -> None:
    tmp = DEST.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, separators=(",", ":"))
    tmp.replace(DEST)


def main() -> int:
    shelf = diskcache.load(ondolist.CACHE_KEY)
    if not shelf:
        raise SystemExit("Cannot run: cached Ondo shelf is missing.")
    records = _load()
    if records.get("method", {}).get("range") != RANGE:
        records = {"method": {}, "bars": {}, "failed": {}}
    method = records.get("method") or {}
    method.setdefault("source", "Yahoo Finance daily chart via Moli; USD, EQUITY/ETF only")
    method["range"] = RANGE
    method["interval"] = INTERVAL
    method.setdefault("proxy_basis",
                      "underlying share bars; official current ratio applied by ondopeso")
    records["method"] = method
    records.setdefault("bars", {})
    records.setdefault("failed", {})

    wanted = []
    for ticker in ondolist.tickers(shelf[1]) + ondolist.portfolios(shelf[1]):
        yahoo = markets.yahoo_symbol(ticker)
        saved = records["bars"].get(yahoo) or []
        if not yahoo or yahoo in records["failed"] or len(saved) >= 2:
            continue
        wanted.append((ticker, yahoo))
    wanted.sort(key=lambda pair: pair[1])
    print(f"wanted {len(wanted)} symbols; have {len(records['bars'])} bars", flush=True)

    pending = [yahoo for _ticker, yahoo in wanted]
    for start in range(0, len(pending), BATCH):
        chunk = pending[start:start + BATCH]
        urls = {_url(yahoo): yahoo for yahoo in chunk}
        try:
            answers = server.moli_batch_get(list(urls))
        except server.UpstreamError as exc:
            faults.note("shelf history batch", exc)
            print(f"batch {start} failed: {exc}", flush=True)
            continue
        for url, yahoo in urls.items():
            status, body = answers.get(url, (0, ""))
            rows = _parse(yahoo, body) if status == 200 else None
            if rows:
                records["bars"][yahoo] = rows
                records["failed"].pop(yahoo, None)
            else:
                records["failed"][yahoo] = status
        records["method"]["collected_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        _save(records)
        got = sum(1 for yahoo in chunk if yahoo in records["bars"])
        print(f"batch {start}: {got}/{len(chunk)}; total {len(records['bars'])}", flush=True)
        time.sleep(0.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
