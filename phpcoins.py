"""Crypto priced in pesos (`BTC-PHP`): each dollar close times the day's USD/PHP.

A calculated series, not a traded one. The dollar close is the coin's own chart
(`crypto.py`, a USDT pair), and the peso rate for its day is, in order:

1. **BSP**, the central bank's daily rate (`research/bsp-usdphp.json`, a saved
   copy: bsp.gov.ph refuses scripts). BSP lists on date D the weighted average
   of the *previous* banking day's trading, so day T takes the figure listed on
   the next banking day.
2. **Wise**, for weekdays BSP has no figure for (Philippine holidays, days
   newer than the saved copy, today).
3. **Coins.ph USDC/PHP**, for Saturdays and Sundays.

The newest bar must have a rate for its own day, or nothing is drawn.

Every asset app.ondo.finance lists is charted the same way as ticker + `PHP`
with no dash (`MCDPHP`, `USDYPHP`); `ondopeso` reads its dollar figure.
"""

from __future__ import annotations

import datetime
import json
import re
import time
from pathlib import Path

import coinsph
import crypto
import faults
import reversal
import ondopeso
import onset
import trend
import wise

SYMBOL_RE = re.compile(r"^([A-Z0-9]{2,10})-PHP$")
BSP_FILE = Path(__file__).resolve().parent / "research" / "bsp-usdphp.json"
DAY = 86400
# A past day with no source at all takes the last rate this close behind it.
CARRY_DAYS = 5
COINS_INFO = "https://api.pro.coins.ph/openapi/v1/exchangeInfo"

_bsp: dict[int, float] | None = None


class RateError(RuntimeError):
    """The series cannot be confirmed now: a source or today's rate is missing."""


def base_of(symbol: str) -> str | None:
    """`BTC-PHP` -> `BTC`, `MCDPHP` -> `MCD` (Ondo), else None."""
    ondo = ondopeso.ticker_of(symbol)
    if ondo:
        return ondo
    m = SYMBOL_RE.fullmatch((symbol or "").strip().upper())
    return m.group(1) if m else None


def _stamp(iso: str) -> int:
    day = datetime.date.fromisoformat(iso)
    return (day - datetime.date(1970, 1, 1)).days * DAY


def bsp_rates() -> dict[int, float]:
    """{trading day: BSP rate}, the listed figures moved back one banking day."""
    global _bsp
    if _bsp is None:
        try:
            listed = json.loads(BSP_FILE.read_text())["published"]
        except (OSError, ValueError, KeyError) as exc:
            faults.note("bsp rates file", exc)
            return {}
        days = sorted(listed)
        _bsp = {_stamp(day): float(listed[after])
                for day, after in zip(days, days[1:])}
    return _bsp


def rate_table(days: list[int], now: float | None = None) -> dict[int, tuple[float, str]]:
    """{day: (pesos per dollar, source)} for UTC days; a day with none is absent."""
    now = time.time() if now is None else now
    today = int(now) // DAY * DAY
    bsp = bsp_rates()
    market = {p["t"]: p["c"] for p in wise.usd_bars("PHP", now)}
    try:
        coins, age, stale = coinsph.daily()
    except coinsph.CoinsError as exc:
        faults.note("php coins rate", exc)
        coins, age, stale = {}, 0.0, True

    out: dict[int, tuple[float, str]] = {}
    for day in sorted(set(days)):
        weekend = coinsph.is_weekend(day)
        # An old Coins.ph copy is not today's price.
        coin = None if day == today and (stale or age > 2 * coinsph.CACHE_TTL) \
            else coins.get(day)
        choices = [] if weekend else [(bsp.get(day) if day < today else None, "BSP"),
                                      (market.get(day), "Wise")]
        choices.append((coin, "Coins.ph"))
        found = next(((rate, src) for rate, src in choices if rate), None)
        if found is None and day < today:
            for back in range(1, CARRY_DAYS + 1):
                earlier = day - back * DAY
                rate = bsp.get(earlier) or market.get(earlier)
                if rate:
                    found = (rate, "carried")
                    break
        if found:
            out[day] = found
    return out


_listed: tuple[float, set] = (0.0, set())


def coins_bases(now: float | None = None) -> set:
    """The coins Coins.ph trades against the peso, or the last list read."""
    global _listed
    now = time.time() if now is None else now
    # A failed read is retried after five minutes, not on every search.
    if now - _listed[0] < (3600 if _listed[1] else 300):
        return _listed[1]
    try:
        info = coinsph._get_json(COINS_INFO)
        bases = {s["baseAsset"] for s in info["symbols"]
                 if s.get("quoteAsset") == "PHP"
                 and str(s.get("status")).lower() == "trading"}
    except (coinsph.CoinsError, KeyError, TypeError) as exc:
        faults.note("coins.ph pair list", exc)
        _listed = (now - 3300 if _listed[1] else now, _listed[1])
        return _listed[1]
    _listed = (now, bases)
    return bases


def _kraken_card(base: str, interval: str) -> tuple[dict, list] | None:
    """A coin Binance has no pair for, in dollars from Kraken (USDT, BGB)."""
    rows = crypto._kraken_rows(base, interval, crypto.KRAKEN_MAX_BARS)
    if not rows:
        return None
    record = crypto.identity_index()["by_symbol"].get(base) or {}
    card = {"name": f"{record.get('name') or base} USD", "source": "Kraken",
            "type": "CRYPTOCURRENCY", "liveLastBar": True,
            "coinRank": record.get("rank")}
    return card, [{"t": r[0] // 1000, "c": r[4], "v": r[5]} for r in rows]


def _coins_trades(base: str, interval: str) -> tuple[dict, list]:
    """Coins.ph's own peso trades, for a coin with no dollar source (FORM, RON)."""
    step = "1w" if interval == "1wk" else "1d"
    try:
        rows = coinsph._get_json(
            f"{coinsph.KLINES}?symbol={base}PHP&interval={step}&limit=1000")
        bars = [{"t": int(r[0]) // 1000, "c": float(r[4]), "v": float(r[5])}
                for r in rows if float(r[4]) > 0]
    except (coinsph.CoinsError, TypeError, ValueError, IndexError) as exc:
        raise RateError(f"Coins.ph did not answer for {base}/PHP.") from exc
    if not bars:
        raise RateError(f"Coins.ph has no {base}/PHP trades.")
    card = {"name": f"{base} USD", "source": "Coins.ph",
            "type": "CRYPTOCURRENCY", "liveLastBar": True}
    return card, bars


def _usd_bars(base: str, span: str, interval: str) -> tuple[dict, list] | None:
    """The coin's payload and all its bars (history first, then drawn).

    Dollar bars from Binance, else Kraken; else Coins.ph's peso trades. None
    when this is no coin the page can price. A silent source
    raises, so another site's peso series is never drawn in its place.
    """
    if crypto.coin(base + "-USD") is None:
        if not crypto.binance_pairs():
            raise RateError("The coin list did not load.")
        crypto.identity_index()
        found = _kraken_card(base, interval)
        if found:
            return found
        return _coins_trades(base, interval) if base in coins_bases() else None
    card = crypto.chart(base + "-USD", span, interval)
    bars = list(card.get("historyTail") or []) + [
        {"t": p["t"], "c": p["c"], "v": v}
        for p, v in zip(card["points"], card["volumes"])]
    # A coin Binance listed lately (HYPE, 2026-09-24): the older days are
    # read from Kraken and put in front.
    cover = crypto.RANGE_DAYS.get(span, crypto.RANGE_DAYS["3mo"])
    if (interval == "1d" and card.get("source") == "Binance"
            and len(bars) < min(cover, 1000) - 3
            and not card.get("historyTail")
            and bars[-1]["t"] - bars[0]["t"] < (cover - 3) * DAY):
        older = [{"t": row[0] // 1000, "c": row[4], "v": row[5]}
                 for row in crypto._kraken_rows(base, "1d", crypto.KRAKEN_MAX_BARS)
                 if row[0] // 1000 < bars[0]["t"]]
        if older:
            card = dict(card, source="Binance + Kraken")
            bars = older + bars
    return card, bars


def _rate_day(stamp: int, interval: str, today: int) -> int:
    """The day whose rate prices a bar. A past week takes its last weekday."""
    day = stamp - stamp % DAY
    if interval != "1wk":
        return min(day, today)
    day = min(day + 6 * DAY, today)
    while day < today and coinsph.is_weekend(day):
        day -= DAY
    return day


def chart(symbol: str, span: str, interval: str, now: float | None = None,
          label: bool = True) -> dict | None:
    """The peso payload, or None when this is not a coin the page can price.

    `label=False` leaves `trend` empty, for a scan judging the bars itself.

    Raises `RateError` when the newest bar has no current rate.
    """
    base = base_of(symbol)
    if base is None:
        return None
    now = time.time() if now is None else now
    ondo = ondopeso.ticker_of(symbol)
    try:
        found = (ondopeso.bars(ondo, span, interval, now) if ondo
                 else _usd_bars(base, span, interval))
    except ondopeso.Unavailable as exc:
        raise RateError(str(exc)) from exc
    except crypto.CryptoNotTrading as exc:
        faults.note("php coin bars", exc)
        return None
    except crypto.CryptoError as exc:
        raise RateError(f"The price of {base} did not load.") from exc
    if found is None:
        return None
    card, bars = found
    pre_rows: list[dict] = []
    preipo_before = ""
    preipo_source = ""
    if ondo == "ANT" and interval == "1d" and bars:
        # Ondo's ANT token launched with the Nasdaq listing, so its own history
        # starts on 2026-11-19. The local CSV carries Anthropic's equivalent
        # share prices from before the listing; priced in pesos at each day's
        # USD/PHP rate, they become the same series as every other Ondo bar.
        import preipo
        first = bars[0]["t"] // DAY * DAY
        pre_rows = [row for row in preipo.csv_rows(ondo)
                    if _stamp(row["day"]) < first]
        if pre_rows:
            pre = [{"t": _stamp(row["day"]), "c": row["c"], "v": 0}
                   for row in pre_rows]
            bars = pre + bars
            preipo_before = datetime.datetime.fromtimestamp(
                first, datetime.timezone.utc).date().isoformat()
            preipo_source = preipo.CSV_FILE.name
    traded = card["source"] == "Coins.ph"       # already in pesos
    today = int(now) // DAY * DAY
    closes_on = [_rate_day(bar["t"], interval, today) for bar in bars]
    if traded:
        if today - closes_on[-1] > (8 if interval == "1wk" else 1) * DAY:
            raise RateError(f"No current Coins.ph trade for {symbol}.")
        rates = {day: (1.0, "Coins.ph trade") for day in closes_on}
    else:
        rates = rate_table(closes_on, now)
    if closes_on[-1] not in rates:
        raise RateError(f"No current USD/PHP rate for {symbol}.")

    peso = []
    for bar, day in zip(bars, closes_on):
        if day not in rates:
            continue
        rate, source = rates[day]
        row = {"t": bar["t"], "c": round(bar["c"] * rate, 8), "v": bar["v"],
               "src": source, "rate": rate}
        if bar.get("proxy"):
            row["proxy"] = True
            row.update({k: round(bar[k] * rate, 8) for k in ("o", "h", "l") if k in bar})
        peso.append(row)
    cut = 0
    if interval != "1wk":
        months = crypto.RANGE_MONTHS.get(span)
        if months:
            drawn = onset.window([b["t"] for b in peso], len(peso) - 1,
                                 int(now), months=months)
            cut = drawn[0] if drawn else 0
    tail, shown = peso[:cut], peso[cut:]
    preipo_meta = None
    if pre_rows:
        import preipo
        shown_days = {b["t"] for b in shown}
        drawn_pre = [r for r in pre_rows if _stamp(r["day"]) in shown_days]
        preipo_meta = {
            "bars": len(drawn_pre),
            "from": drawn_pre[0]["day"] if drawn_pre else None,
            "to": drawn_pre[-1]["day"] if drawn_pre else None,
            "tail": len(pre_rows) - len(drawn_pre),
            "source": preipo_source,
            "note": preipo.csv_note(drawn_pre, preipo_before, in_pesos=True),
        }
    points = [{k: b[k] for k in ("t", "c", "proxy", "o", "h", "l") if k in b}
              for b in shown]
    volumes = [b["v"] for b in shown]
    try:
        closes = [p["c"] for p in points]
        call = trend.classify(closes, volumes) if label else None
        if call and interval == "1d":
            call = reversal.apply(call, *reversal.series(points, tail), symbol, span)
    except ValueError:
        call = None
    last = points[-1]["c"]
    counts: dict[str, int] = {}
    for bar in shown:
        counts[bar["src"]] = counts.get(bar["src"], 0) + 1
    name = card["name"].removesuffix(" USD")
    out = dict(card)
    out.update({
        "symbol": f"{base}PHP" if ondo else f"{base}-PHP",
        "name": f"{name} PHP",
        "currency": "PHP",
        "exchange": ("Coins.ph trades" if traded
                     else f"{card['source']} × USD/PHP"),
        "source": card["source"],
        "priceHint": crypto.price_hint(last),
        "previousClose": points[-2]["c"] if len(points) > 1 else None,
        "marketPrice": last,
        "points": points,
        "volumes": volumes,
        "historyTail": [{"t": b["t"], "c": b["c"], "v": b["v"]} for b in tail],
        "trend": call,
        "synthetic": not traded,
        "fx": None if traded else {"rate": shown[-1]["rate"],
                                   "source": shown[-1]["src"], "days": counts},
    })
    if ondo:
        del out["volumes"]                      # a published price trades nothing
        if out.get("extended", {}).get("sharesPerToken"):
            out["extended"] = dict(out["extended"], bars=sum(bool(b.get("proxy")) for b in shown))
    if preipo_meta:
        out["preipo"] = preipo_meta
    return out
