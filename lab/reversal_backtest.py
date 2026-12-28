"""Backtest of the shipped label (`reversal.py`) in every market and range.

Buy at the next price after the label turns bullish; sell at the next price
after the first day it is not. Rules are read from `reversal.RULES`, never
kept here. The day-by-day replay is slow in Python, so `reversal_fast.c` does
it, and every run first checks random days against `reversal.replay`.

Do not run this from the page: it rewrites its report in `research/`.
"""

from __future__ import annotations

import _paths  # noqa: F401
import ctypes
import datetime
import json
import math
import random
import subprocess
import sys
import tempfile
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import adaptive_payoff
import bigjson
import ondo_one_month_backtest
import ondo_one_year_backtest
import reversal

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "research" / "reversal-backtest.json"
CRYPTO = ROOT / "research" / "crypto-daily-2017.json"
DAY = 86400
JUMP = 2.5            # a one-day move past this may be a bad price or a split


def stamp(year, month=1):
    return int(datetime.datetime(year, month, 1, tzinfo=datetime.timezone.utc).timestamp())


CUT = {"pse": stamp(2024), "share": stamp(2024), "sharephp": stamp(2024),
       "crypto": stamp(2025), "token": stamp(2026, 10), "tokenphp": stamp(2026, 10)}
MARKET = {"pse": "pse", "crypto": "crypto"}
LIB = None


def library():
    global LIB
    if LIB is None:
        out = Path(tempfile.mkdtemp()) / "fast.dylib"
        subprocess.run(["cc", "-O3", "-shared", "-fPIC", "-o", str(out),
                        str(Path(__file__).with_name("reversal_fast.c")), "-lm"], check=True)
        LIB = ctypes.CDLL(str(out))
        LIB.exact.restype = None
    return LIB


def labels(stamps, closes, span, rule, lookback, first):
    n = len(closes)
    logs = [math.log(c) for c in closes]
    total = [0.0]
    for i in range(1, n):
        total.append(total[-1] + abs(logs[i] - logs[i - 1]))
    window = [bisect_left(stamps, t - reversal.SPAN_DAYS[span] * DAY) for t in stamps]
    start = [bisect_left(stamps, t - lookback * DAY) for t in stamps]
    args = [rule.rise, rule.trail, -99 if rule.strength is None else rule.strength,
            rule.high, rule.confirm, 99 if rule.spike is None else rule.spike]
    out = (ctypes.c_byte * n)()
    library().exact((ctypes.c_double * n)(*logs), (ctypes.c_double * n)(*total),
                    (ctypes.c_int * n)(*window), (ctypes.c_int * n)(*start),
                    ctypes.c_int(n), ctypes.c_int(first), (ctypes.c_double * 6)(*args), out)
    return out


def walk(task):
    """Every trade of one series: {span: [(net, bought, sold, jump)]}, and checks."""
    name, symbol, opens, closes, stamps, cost = task
    market = MARKET.get(name, "ondo")
    n, trades, checked, wrong = len(closes), {}, 0, 0
    pick = random.Random(symbol + name)
    jumps = [0]
    for i in range(1, n):
        move = closes[i] / closes[i - 1]
        jumps.append(jumps[-1] + (move > JUMP or move < 1 / JUMP))
    for span, days in reversal.SPAN_DAYS.items():
        first = bisect_left(stamps, stamps[0] - stamps[0] % DAY + days * DAY)
        if first > n - 3:
            continue
        rule = reversal.RULES[(market, span)]
        lookback = (reversal.PSE_LOOKBACK if market == "pse" else reversal.LOOKBACK)[span]
        got = labels(stamps, closes, span, rule, lookback, first)
        for end in pick.sample(range(first, n), min(3, n - first)):
            live = reversal.replay(stamps, closes, end, span, rule, lookback)
            checked += 1
            wrong += bool(got[end]) != bool(live and live["label"] == "bullish")
        rows, bought = [], None
        for t in range(first, n):
            if bought is None and got[t] and t + 1 < n:
                bought = t
            elif bought is not None and not got[t]:
                last = t + 1 < n
                price, sold, fee = ((opens[t + 1], t + 1, cost) if last
                                    else (closes[-1], n - 1, cost / 2))
                rows.append((price / opens[bought + 1] - 1 - fee, stamps[bought],
                             stamps[sold], jumps[sold] != jumps[max(0, bought - 1)]))
                bought = None
        if bought is not None:
            rows.append((closes[-1] / opens[bought + 1] - 1 - cost / 2, stamps[bought],
                         stamps[-1], jumps[-1] != jumps[max(0, bought - 1)]))
        trades[span] = rows
    return name, trades, checked, wrong


def cell(rows):
    if not rows:
        return {"trades": 0}
    nets = sorted(r[0] for r in rows)
    return {"trades": len(nets), "meanNetPct": round(100 * sum(nets) / len(nets), 2),
            "medianNetPct": round(100 * nets[len(nets) // 2], 2),
            "winPct": round(100 * sum(v > 0 for v in nets) / len(nets), 1)}


def jobs():
    tokens = adaptive_payoff._load_ondo()[0]
    shares, peso_shares = ondo_one_year_backtest.share_jobs()
    out = [("pse", *j[:6]) for j in adaptive_payoff._load_pse()[0]]
    out += [("token", *j[:6]) for j in tokens]
    out += [("tokenphp", *j[:6]) for j in ondo_one_month_backtest.php_jobs(tokens)]
    out += [("share", *j[:6]) for j in shares] + [("sharephp", *j[:6]) for j in peso_shares]
    history = json.loads(bigjson.BigJson(CRYPTO).read_text())
    out += [("crypto", k, "crypto", [r[1] for r in b[:-1]], [r[2] for r in b[:-1]],
             [r[0] for r in b[:-1]], 0.002) for k, b in history.items() if len(b) > 40]
    return [(name, sym, [float(v) for v in o], [float(v) for v in c], [int(v) for v in s], cost)
            for name, sym, _kind, o, c, s, cost in out]


def main():
    pool: dict = {}
    checked = wrong = 0
    with ProcessPoolExecutor(8) as ex:
        for name, trades, some, bad in ex.map(walk, jobs(), chunksize=4):
            checked, wrong = checked + some, wrong + bad
            for span, rows in trades.items():
                pool.setdefault((name, span), []).extend(rows)
    if wrong:
        sys.exit(f"{wrong} of {checked} days differ from reversal.replay; nothing written")
    report = {"built": datetime.date.today().isoformat(), "daysCheckedAgainstLive": checked,
              "rules": {f"{m}/{s}": r._asdict() for (m, s), r in reversal.RULES.items()},
              "cells": {}}
    for name, cut in CUT.items():
        for span in reversal.SPAN_DAYS:
            rows = pool.get((name, span), [])
            got = {"all": cell(rows), "earlier": cell([r for r in rows if r[2] < cut]),
                   "later": cell([r for r in rows if r[1] >= cut]),
                   "withoutJumps": cell([r for r in rows if not r[3]]),
                   "withoutTop1Pct": cell(sorted(rows)[:max(1, int(len(rows) * .99))] if rows else [])}
            report["cells"][f"{name}/{span}"] = got
            print("%-9s%-4s" % (name, span), " | ".join(
                "%s %5d %+7.2f" % (k[:12], v["trades"], v.get("meanNetPct", 0)) for k, v in got.items()))
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    print("days checked against the live label:", checked, "wrong:", wrong)


if __name__ == "__main__":
    main()
