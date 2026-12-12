"""Identify a Treasury futures roll from matching daily contract prints."""
import datetime as dt
import json
import math
from zoneinfo import ZoneInfo

import rates

CHICAGO = ZoneInfo("America/Chicago")


def contracts(symbol, today):
    if symbol not in {r["symbol"] for r in rates.CONTRACTS}:
        raise ValueError("Choose a Treasury future.")
    quarter = today.year * 4 + (today.month - 1) // 3
    return [f"{symbol[:-2]}{'HMUZ'[q % 4]}{q // 4 % 100:02}.CBT"
            for q in range(quarter - 2, quarter + 3)]


def daily(body):
    results = json.loads(body)["chart"].get("result")
    if not results:
        return {}
    row = results[0]
    fields = row["indicators"]["quote"][0]
    bars = {}
    for stamp, *values in zip(row.get("timestamp", []), *(fields.get(k, []) for k in
                              ("open", "high", "low", "close", "volume"))):
        day = dt.datetime.fromtimestamp(stamp, CHICAGO).date().isoformat()
        bars[day] = tuple(values) if all(isinstance(v, (int, float)) and math.isfinite(v)
                                         for v in values) and values[-1] > 0 else None
    return bars


def switches(series, dated):
    previous = None
    marks = []
    for day, bar in sorted(series.items()):
        hits = [name for name, rows in dated.items() if bar and rows.get(day) == bar]
        current = hits[0] if len(hits) == 1 else None
        if current and previous and previous != current:
            marks.append({"day": day, "from": previous, "to": current})
        previous = current
    return marks


def read(symbol):
    import server as S
    names = contracts(symbol, dt.datetime.now(CHICAGO).date())
    urls = {name: S.chart_key(name, "3mo", "1d") for name in [symbol, *names]}
    answers = S.moli_batch_get(list(urls.values()))
    rows = {}
    for name, url in urls.items():
        status, body = answers[url]
        if status == 404 and name != symbol:
            continue
        if status != 200:
            raise ValueError("Contract prices unavailable.")
        rows[name] = daily(body)
    return {"marks": switches(rows.pop(symbol), rows)}
