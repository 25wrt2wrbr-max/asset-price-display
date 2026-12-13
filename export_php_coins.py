#!/usr/bin/env python3
"""Export crypto priced in pesos, beside real Coins.ph closes, to ~/Downloads.

Run from the project folder: python3 export_php_coins.py
The peso math is phpcoins.py's own (phpcoins.rate_table).
"""

from __future__ import annotations

import csv
import datetime
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import server  # noqa: F401  (first: wires the fetch fallbacks, settles imports)
import coinsph
import crypto
import phpcoins

FIRST = ["BTC", "ETH", "SOL", "BNB", "XRP", "BCH", "ZEC", "HYPE", "DOGE"]
INFO = "https://api.pro.coins.ph/openapi/v1/exchangeInfo"
START = int(datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc).timestamp())
DAY = 86400
NAME = "crypto-php-synthetic-2026-12-13"
COLUMNS = ["coin", "date_utc", "usd_close", "usd_source", "usdphp", "fx_source",
           "bsp_listed_on", "php_synthetic", "coins_php_close", "gap_pct",
           "forming"]


def iso(stamp: int) -> str:
    return datetime.datetime.fromtimestamp(
        stamp, datetime.timezone.utc).strftime("%Y-%m-%d")


def num(value: float, places: int = 10) -> str:
    return f"{value:.{places}f}".rstrip("0").rstrip(".")


def retry(fn, *args):
    for attempt in range(4):
        try:
            return fn(*args)
        except (crypto.CryptoError, coinsph.CoinsError):
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def binance_history(ticker: str, now: float) -> dict:
    """{day: (close, "Binance", forming)} from START, paged by startTime."""
    out, start = {}, START * 1000
    while True:
        rows = retry(crypto._get_json, f"{crypto.BINANCE_KLINES}?symbol={ticker}"
                     f"&interval=1d&limit=1000&startTime={start}")
        if not isinstance(rows, list):
            raise crypto.CryptoError(f"bad klines for {ticker}")
        for row in rows:
            out[int(row[0]) // 1000] = (float(row[4]), "Binance",
                                        int(row[6]) > now * 1000)
        if len(rows) < 1000:
            return out
        start = int(rows[-1][0]) + DAY * 1000


def usd_history(base: str, now: float) -> dict | str:
    """The coin's dollar days, or a short reason when it cannot be priced."""
    resolved = crypto.coin(base + "-USD")
    if resolved is None:
        # No Binance pair (USDT, BGB): Kraken, as on the chart.
        bars = {row[0] // 1000: (float(row[4]), "Kraken", row[6] > now * 1000)
                for row in crypto._kraken_rows(base, "1d", crypto.KRAKEN_MAX_BARS)
                if row[0] // 1000 >= START}
        return bars or "no dollar price on Binance or Kraken"
    bars = binance_history(resolved["ticker"], now)
    last = max(bars, default=0)
    dead = now - (last + DAY) > crypto.STALE_BAR_DAYS * DAY
    first = min(bars, default=0)
    # Kraken: older days for HYPE (as phpcoins._usd_bars), newer days for a
    # pair Binance has stopped trading.
    if base == "HYPE" or dead:
        for row in crypto._kraken_rows(base, "1d", crypto.KRAKEN_MAX_BARS):
            day = row[0] // 1000
            older = base == "HYPE" and day < first
            newer = dead and day > last
            if day >= START and (older or newer or not bars):
                bars[day] = (float(row[4]), "Kraken", row[6] > now * 1000)
    if not bars or now - (max(bars) + DAY) > crypto.STALE_BAR_DAYS * DAY:
        return "not trading on Binance or Kraken"
    return bars


def coins_history(symbol: str) -> dict:
    """{day: (close, volume)} of a Coins.ph pair, paged back with endTime."""
    out, end = {}, None
    while True:
        url = f"{coinsph.KLINES}?symbol={symbol}&interval=1d&limit=1000"
        if end is not None:
            url += f"&endTime={end}"
        rows = retry(coinsph._get_json, url)
        if not isinstance(rows, list):
            raise coinsph.CoinsError(f"bad klines for {symbol}")
        if not rows:
            return out
        for row in rows:
            day = int(row[0]) // 1000
            day -= day % DAY
            if day >= START and float(row[4]) > 0:
                out[day] = (float(row[4]), float(row[5]))
        oldest = min(int(row[0]) for row in rows)
        if oldest // 1000 <= START or (end is not None and oldest > end):
            return out
        end = oldest - 1


def listed_dates() -> dict:
    """{trading day: date BSP lists its figure}, the same pairing bsp_rates uses."""
    days = sorted(json.loads(phpcoins.BSP_FILE.read_text())["published"])
    return {phpcoins._stamp(day): after for day, after in zip(days, days[1:])}


def new_folder() -> Path:
    root = Path.home() / "Downloads"
    folder, n = root / NAME, 1
    while folder.exists():
        n += 1
        folder = root / f"{NAME}-{n}"
    folder.mkdir()
    return folder


def pct(values: list, share: float) -> float:
    ordered = sorted(values)
    spot = (len(ordered) - 1) * share
    low = int(spot)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (spot - low)


def readme(coins: list, skipped: dict, rows: int) -> str:
    lines = [
        "Crypto priced in pesos, daily, from 2021-01-01 where data exists.",
        f"File: crypto-php-daily.csv, {rows} rows, {len(coins)} coins.",
        "",
        "php_synthetic is a calculated price, not a traded one.",
        "It is the dollar close (Binance USDT, or Kraken USD) times the peso rate of the same UTC day.",
        "coins_php_close is the real Coins.ph daily close. Blank means none.",
        "gap_pct is Coins.ph minus synthetic, as a percent of synthetic.",
        "",
        "Columns",
        "coin: ticker",
        "date_utc: day of the daily bar, UTC",
        "usd_close: dollar close",
        "usd_source: Binance or Kraken",
        "usdphp: pesos per dollar",
        "fx_source: BSP, Wise, Coins.ph, or carried (an earlier rate, up to 5 days old)",
        "bsp_listed_on: date BSP lists the figure. Blank when the rate is not BSP.",
        "php_synthetic: usd_close times usdphp",
        "forming: 1 means the day was still open at run time, so prices can change.",
        "",
        "BSP lists on one day the average of the banking day before, so each",
        "figure is moved back one banking day.",
        "Coins.ph USDC/PHP fills weekends.",
        "A row with no usd_close has only the real Coins.ph close: no dollar",
        "source reaches it (FORM, RON, early HYPE, older USDT and USDC days).",
        "A blank rate means no source had one for the day.",
        "Two coins can share a ticker on two exchanges. Check gap_pct before use.",
        "",
        "HYPE dollar prices start 2026-01-28, the first day Kraken answers.",
        "ZEC has no trading PHP pair on Coins.ph.",
        "TRUMP 2025-01-19: the Coins.ph close had zero volume. Ignore its gap.",
        "Only Coins.ph pairs with status trading are included.",
        "",
        "Skipped coins",
    ]
    lines += [f"{coin}: {why}" for coin, why in skipped.items()] or ["none"]
    return "\n".join(lines) + "\n"


def main() -> int:
    now = time.time()
    if not crypto.identity_index()["ordered"] or not crypto.binance_pairs():
        print("coin index or Binance pair list unavailable", file=sys.stderr)
        return 1
    info = json.loads(json.dumps(retry(coinsph._get_json, INFO)))
    pairs = {s["baseAsset"]: s["symbol"] for s in info["symbols"]
             if s.get("quoteAsset") == "PHP" and s.get("status") == "trading"}
    wanted = FIRST + [b for b in pairs if b not in FIRST]

    def fetch(base):
        usd = usd_history(base, now)
        real = coins_history(pairs[base]) if base in pairs else {}
        if isinstance(usd, str):
            # Coins.ph trades it, so its real peso closes are still listed.
            return base, {} if real else usd, real
        return base, usd, real

    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(fetch, wanted))
    skipped = {base: usd for base, usd, _ in got if isinstance(usd, str)}
    got = [g for g in got if not isinstance(g[1], str)]

    days = sorted({day for _, usd, real in got for day in [*usd, *real]})
    rates = phpcoins.rate_table(days, now)
    # The app keeps 1000 days of USDC/PHP; older weekends are paged in here.
    weekend = coins_history("USDCPHP")
    for day in days:
        if (coinsph.is_weekend(day) and day in weekend
                and rates.get(day, (0, "carried"))[1] == "carried"):
            rates[day] = (weekend[day][0], "Coins.ph")
    listed = listed_dates()

    rows, stats = [], {}
    for base, usd, coins in got:
        gaps = []
        every = sorted({*usd, *coins})
        today = int(now) // DAY * DAY
        for day in every:
            close, source, forming = usd.get(day, (None, "", day >= today))
            rate, fx = rates.get(day, (None, ""))
            real = coins.get(day)
            synth = close * rate if rate and close else None
            gap = (real[0] - synth) / synth * 100 if real and synth else None
            rows.append([
                base, iso(day), num(close) if close else "", source,
                num(rate, 6) if rate else "", fx,
                listed.get(day, "") if fx == "BSP" else "",
                num(synth, 8) if synth else "",
                num(real[0]) if real else "",
                f"{gap:.4f}" if gap is not None else "",
                int(forming)])
            if gap is not None and not forming:
                gaps.append({"date": iso(day), "gap": round(gap, 3), "fx": fx,
                             "vol": real[1], "coins": real[0],
                             "synth": round(synth, 8)})
        size = [abs(g["gap"]) for g in gaps]
        stats[base] = {
            "rows": len(every), "first": iso(every[0]), "last": iso(every[-1]),
            "compared": len(gaps),
            "coins_first": gaps[0]["date"] if gaps else None,
            "median": round(statistics.median(size), 3) if size else None,
            "p95": round(pct(size, 0.95), 3) if size else None,
            "over3": [g for g in gaps if abs(g["gap"]) > 3],
        }

    folder = new_folder()
    with open(folder / "crypto-php-daily.csv", "x", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    with open(folder / "README.txt", "x") as handle:
        handle.write(readme([g[0] for g in got], skipped, len(rows)))

    fx_counts, blank = {}, []
    for row in rows:
        fx_counts[row[5] or "blank"] = fx_counts.get(row[5] or "blank", 0) + 1
        if not row[5]:
            blank.append(row[1])
    print(json.dumps({"folder": "~/Downloads/" + folder.name, "rows": len(rows),
                      "fx": fx_counts, "blank_days": sorted(set(blank)),
                      "skipped": skipped, "stats": stats}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
