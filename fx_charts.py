"""Currency charts Yahoo cannot be trusted with: ECB crosses and the weekend proxy.

Split out of server.py; behaviour unchanged. Every name here is re-exported from
`server`, and the code reaches its names through `S.`, so a test that patches
`server.<name>` still reaches it.
"""

from __future__ import annotations

import math
import queue
import re
import threading
import time

import coinsph
import crypto
import ecb
import faults
import moli_client
import pse
import trend
import wise

import server as S


def fx_cross_chart(symbol: str, span: str, interval: str,
                   snapshot: dict | None = None) -> dict:
    """Chart a currency cross Yahoo quotes but has no history for.

    `JPYPHP=X` answers with a live price and a single bar: a pair with no
    dollar leg has no series upstream. The legs that compose it do -- `PHP=X`
    and `JPY=X` are fully charted -- so the cross is divided out of them, both
    expressed per dollar: value of one quote-unit over value of one base-unit.
    Where Yahoo did answer with its own snapshot, that quote's name, currency
    and live price ride along, so the headline number stays Yahoo's even though
    the bars beneath it are composed.

    Raises LookupError when the legs share too few days to draw, and lets
    UpstreamError / ZeroDivisionError through from the legs; the caller treats
    every failure as "serve what Yahoo gave" rather than failing the symbol.
    """
    base, quote = symbol[:3], symbol[3:6]

    leg_sources: set[str] = set()

    def per_usd(code: str) -> list[dict]:
        # `JPY=X` quotes yen *per* dollar, but `EUR=X` quotes dollars *per*
        # euro -- market convention, not a Yahoo quirk -- so those legs invert.
        data = S.chart_data(f"{code}=X", span, interval)
        # A disk copy or a stopped leg is an old price: a cross divided out of
        # it would be stamped fresh and saved, so the chart would show old bars
        # as new (invariant 6). No cross is better than an old one.
        # A `cached` that only the weekend proxy stamped (Coins.ph silent) says
        # nothing about Yahoo's weekday bars, which are what a cross is made of.
        if ((data.get("cached") and not data.get("weekendOnlyStale"))
                or data.get("staleDays") is not None):
            raise LookupError(f"{code}=X leg is not a fresh reading.")
        leg_sources.add("TradingView" if str(data.get("source") or "")
                        .startswith("TradingView") else "Yahoo")
        return [{"t": p["t"], "c": 1.0 / p["c"]} if code in S.USD_QUOTED_BASES else p
                for p in data["points"]]

    base_pts, quote_pts = per_usd(base), per_usd(quote)

    # Legs are matched by trading day, not by exact stamp: Yahoo dates an FX
    # day 23:00 UTC in British summer time and 00:00 UTC in winter, and a leg
    # from TradingView (`tv_fx_chart`) is on 00:00. Two hours forward puts
    # all three on the same calendar day; exact stamps matched only the
    # winter half of a `GELPHP=X` window (25 of ~63 days).
    def day(t) -> int:
        return (int(t) + 2 * 3600) // 86400

    quote_by_day = {day(p["t"]): p["c"] for p in quote_pts}
    points = [{"t": p["t"], "c": round(quote_by_day[day(p["t"])] / p["c"], 6)}
              for p in base_pts if day(p["t"]) in quote_by_day]

    # Each leg's forming daily bar is stamped at its own fetch instant, so the
    # final stamps differ and strict alignment drops today's price. Both last
    # closes *are* today for a daily FX series, so re-append their cross.
    # Only when both last bars fall on one day: otherwise one leg's newest
    # close is from another day and the ratio would mix two days' prices.
    if base_pts and quote_pts and day(base_pts[-1]["t"]) == day(quote_pts[-1]["t"]):
        live_t = max(base_pts[-1]["t"], quote_pts[-1]["t"])
        if not points or day(points[-1]["t"]) < day(live_t):
            points.append({"t": live_t,
                           "c": round(quote_pts[-1]["c"] / base_pts[-1]["c"], 6)})

    if len(points) < 2:
        raise LookupError(f"No shared history for {symbol!r}.")

    out = dict(snapshot or {})
    try:
        out["trend"] = trend.classify([p["c"] for p in points])
    except ValueError:
        out["trend"] = None
    # Yahoo's FX priceHint is often a flat 4. That collapses a micro cross
    # (VND/PHP ~0.0025) so every bar prints the same; take decimals from the
    # rate's size, the same rule micro coins use.
    last = points[-1]["c"]
    out.update({
        "symbol": out.get("symbol") or symbol,
        "name": out.get("name") or f"{base}/{quote}",
        "currency": out.get("currency") or quote,
        "exchange": out.get("exchange") or "CCY",
        "type": "CURRENCY",
        "priceHint": crypto.price_hint(last),
        "previousClose": out.get("previousClose") or points[-2]["c"],
        "marketPrice": out.get("marketPrice") or last,
        "points": points,
        # A leg Yahoo keeps no history for came from TradingView
        # (`tv_fx_chart`); the label names every source the line was cut from.
        "source": ("Yahoo + TradingView (USD legs)"
                   if "TradingView" in leg_sources else "Yahoo (USD legs)"),
    })
    return out


# A Yahoo currency symbol, either a dollar pair (`GEL=X`) or a cross
# (`EURGEL=X`). Group 1 is the three or six letters before `=X`.
FX_ANY_RE = re.compile(r"^([A-Z]{3}|[A-Z]{6})=X$")


TV_FX_DAY_SHIFT = 2 * 3600

# The memo keeps Yahoo's one-bar answer, not this series, so without a copy
# here every read of `GEL=X` -- and of every cross with a lari leg -- would
# start a browser run. Ten minutes: the daily closes barely move inside that,
# and the headline price is Yahoo's live quote anyway.
TV_FX_TTL = 600
_tv_fx_lock = threading.Lock()
_tv_fx_cache: dict[tuple, tuple[float, list]] = {}
_tv_fx_flights: dict[tuple, tuple[threading.Event, list]] = {}


# A good FX read answers in 1-3 s, but any one TradingView socket can hang for
# 20-30 s, mostly while the PSE sweep is reading at startup. Waiting on three in
# turn kept CNYPHP=X blank for 80 s (2026-12-03). So a slow read is not waited
# on: another starts beside it, the first bars win, and the budget caps it all.
# A healthy read takes about half a second and a hung one 13 s or more, so two
# start together and another follows each quiet second (2026-12-03, was one
# read and a 3 s wait: 3-17 s for CNYPHP=X).
TV_FX_AT_ONCE = 2
TV_FX_HEDGE = 1.0
TV_FX_TRIES = 8
# A socket that will open does so in under a second; one that will not takes
# 13 s to say "socket error". Cut it early so its browser slot is free again.
TV_FX_SOCKET_MS = 4_000
TV_FX_BUDGET = 15.0


def _tv_fx_race(tv_symbol: str, count: int, timeframe: str) -> list:
    """The symbol's rows from whichever socket answers first, or []."""
    answers: queue.Queue = queue.Queue()

    def read() -> None:
        moli_client.reserved.on = True
        moli_client.reserved.deadline_ms = TV_FX_SOCKET_MS
        rows = []
        try:
            rows = pse.history_many([tv_symbol], count=count, timeframe=timeframe,
                                    attempts=1).get(tv_symbol) or []
        except Exception as exc:  # noqa: BLE001 - a thread must always answer
            faults.note("fx socket read", exc)
        answers.put(rows)

    deadline = time.monotonic() + TV_FX_BUDGET
    started = finished = 0
    while True:
        for _ in range(TV_FX_AT_ONCE if not started else 1):
            if started < TV_FX_TRIES:
                threading.Thread(target=read, daemon=True).start()
                started += 1
        left = deadline - time.monotonic()
        if left <= 0:
            return []
        try:
            rows = answers.get(
                timeout=min(left, TV_FX_HEDGE) if started < TV_FX_TRIES else left)
        except queue.Empty:
            continue
        finished += 1
        if rows or finished >= TV_FX_TRIES:
            return rows


def _tv_fx_rows(tv_symbol: str, count: int, timeframe: str,
                fresh: bool = False) -> list:
    key = (tv_symbol, count, timeframe)
    while True:
        with _tv_fx_lock:
            hit = _tv_fx_cache.get(key)
            if not fresh and hit and time.time() - hit[0] < TV_FX_TTL:
                return hit[1]
            flight = _tv_fx_flights.get(key)
            if fresh or flight is None:
                mine = _tv_fx_flights[key] = (threading.Event(), [])
                break
        # The same series is already being read: share its answer.
        flight[0].wait()
        return flight[1][0] if flight[1] else []
    try:
        rows = _tv_fx_race(tv_symbol, count, timeframe)
        mine[1].append(rows)
        if rows:
            with _tv_fx_lock:
                _tv_fx_cache[key] = (time.time(), rows)
        return rows
    finally:
        with _tv_fx_lock:
            if _tv_fx_flights.get(key) is mine:
                del _tv_fx_flights[key]
        mine[0].set()


def tv_fx_pair(symbol: str) -> str | None:
    """The six-letter pair TradingView's `FX_IDC:` feed spells this symbol as.

    `GEL=X` is lari per dollar, so `USDGEL`; `EUR=X` is dollars per euro by
    market convention (`USD_QUOTED_BASES`), so `EURUSD`; a cross is itself.
    """
    m = FX_ANY_RE.fullmatch(symbol.strip().upper())
    if not m:
        return None
    code = m.group(1)
    if len(code) == 6:
        return code
    return f"{code}USD" if code in S.USD_QUOTED_BASES else f"USD{code}"


def fx_day_open(bar_t: int, now: float | None = None) -> bool:
    """Whether a daily FX bar stamped `bar_t` (00:00 UTC) is still trading.

    The FX week runs Sunday 22:00 to Friday 22:00 UTC. A Monday bar starts
    forming at Sunday 22:00, so a bar dated today or tomorrow is open while
    that window is.
    """
    now = time.time() if now is None else now
    today = int(now) // 86400 * 86400
    if int(bar_t) not in (today, today + 86400):
        return False
    weekday = time.gmtime(now).tm_wday          # Monday 0 ... Sunday 6
    hour = time.gmtime(now).tm_hour
    if weekday == 5 or (weekday == 4 and hour >= 22):
        return False
    if weekday == 6:
        return hour >= 22 and int(bar_t) == today + 86400
    return int(bar_t) == today


def _tv_fx_request(pair: str, span: str, interval: str) -> tuple[str, int, str]:
    """(TradingView symbol, bar count, timeframe) for one pair's chart."""
    weekly = interval == "1wk"
    wide = S.FETCH_SPAN.get(span, span)
    days = pse.RANGE_DAYS.get(wide, pse.RANGE_DAYS["5y"])
    count = max(60, days // 7 + 8) if weekly else max(60, days * 5 // 7 + 10)
    timeframe = pse.TIMEFRAME_WEEKLY if weekly else pse.TIMEFRAME_DAILY
    return f"FX_IDC:{pair}", count, timeframe


def tv_fx_prefetch(symbol: str, span: str, interval: str) -> None:
    """Start the TradingView read now, beside Yahoo's; `tv_fx_chart` joins it."""
    pair = tv_fx_pair(symbol)
    if pair is not None:
        threading.Thread(target=_tv_fx_rows,
                         args=_tv_fx_request(pair, span, interval),
                         daemon=True).start()


def tv_fx_chart(symbol: str, span: str, interval: str,
                snapshot: dict | None = None, fresh: bool = False) -> dict:
    """Chart a currency Yahoo quotes but keeps no history for, from TradingView.

    Yahoo answers `GEL=X` (and `USDGEL=X`, `EURGEL=X`) with a live price and
    a single bar, so the page drew a one-point chart (seen 2026-12-01). Its
    dollar legs cannot help: the lari leg *is* the one-bar answer. TradingView's
    `FX_IDC:USDGEL` carries the daily closes, and its last close matched
    Yahoo's quote (2.5811) to the digit. Yahoo's snapshot -- name, currency,
    live price -- rides along, as in `fx_cross_chart`.

    Raises LookupError when TradingView has no usable series; the caller then
    keeps Yahoo's snapshot.
    """
    pair = tv_fx_pair(symbol)
    if pair is None:
        raise LookupError(f"{symbol!r} is not a currency symbol.")
    tv_symbol, count, timeframe = _tv_fx_request(pair, span, interval)
    rows = _tv_fx_rows(tv_symbol, count, timeframe, fresh)
    bars = []
    for row in rows:
        try:
            t, c = int(row[0]), float(row[4])
        except (IndexError, TypeError, ValueError):
            continue
        # TradingView opens an FX day at 22:00 UTC the evening before (Monday
        # is stamped Sunday 22:00); Yahoo stamps the same day at 00:00 UTC.
        # Moved onto Yahoo's midnight so a cross divided out of one leg from
        # each (`GELPHP=X` = `GEL=X` over `PHP=X`) finds shared days.
        t = (t + TV_FX_DAY_SHIFT) // 86400 * 86400
        if c > 0:
            bars.append({"t": t, "c": c})
    bars.sort(key=lambda p: p["t"])
    cutoff = time.time() - pse.RANGE_DAYS.get(span, pse.RANGE_DAYS["3mo"]) * 86400
    points = [p for p in bars if p["t"] >= cutoff]
    tail = [p for p in bars if p["t"] < cutoff]
    if len(points) < 2:
        raise LookupError(f"No TradingView history for {symbol!r}.")

    out = dict(snapshot or {})
    last = points[-1]["c"]
    out.update({
        "symbol": out.get("symbol") or symbol,
        "name": out.get("name") or f"{pair[:3]}/{pair[3:]}",
        "currency": out.get("currency") or pair[3:],
        "exchange": out.get("exchange") or "CCY",
        "type": "CURRENCY",
        "priceHint": crypto.price_hint(last),
        "previousClose": points[-2]["c"],
        "marketPrice": out.get("marketPrice") or last,
        "points": points,
        "historyTail": tail,
        "source": "TradingView (FX_IDC)",
    })
    for field in ("barVolumes", "extendedLastBar", "livePrint"):
        out.pop(field, None)
    # The newest bar is the FX day still trading (Monday 00:00 to Friday
    # 22:00 UTC): its close is the latest quote, so it reads "live" and the
    # page re-reads it every minute, the way a Binance day does.
    out["liveLastBar"] = fx_day_open(points[-1]["t"])
    try:
        out["trend"] = trend.classify([p["c"] for p in points])
    except ValueError:
        out["trend"] = None
    return out


def fx_outage_chart(symbol: str, span: str, interval: str) -> dict | None:
    """A currency chart read from TradingView *now*, for when Yahoo does not answer.

    Never from the ten-minute row copy: the page draws only the latest prices.
    None when TradingView has nothing, or its newest bar is not current (the
    FX day trading now, or Friday's over a weekend); the outage then stands.
    """
    try:
        data = tv_fx_chart(symbol, span, interval, fresh=True)
    except (LookupError, pse.PseError, S.UpstreamError) as exc:
        faults.note("fx outage backup", exc)
        return None
    if interval == "1d" and not data.get("liveLastBar"):
        now = time.time()
        today = int(now) // 86400 * 86400
        trading = fx_day_open(today, now) or fx_day_open(today + 86400, now)
        if trading or now - data["points"][-1]["t"] > 3 * 86400:
            return None
    return data


def ecb_route(symbol: str, span: str, interval: str,
              yahoo: dict | None = None) -> dict | None:
    """The ECB payload for a no-USD-leg cross, with Yahoo's headline kept.

    Yahoo fabricates a weekly "Sunday reopen" bar for crosses it does not
    really chart (`EURPHP=X` printed 68.37 on 2026-10-04 against ~70.35
    elsewhere -- a three percent dip that no market ever traded). The ECB's
    daily fix is the honest series: one rate per business day, so a phantom
    Sunday bar is impossible, and Frankfurter serves it keyless. `ecb.chart`
    raises EcbError on a wire failure (an outage -- rescued from disk like any
    other) and LookupError when the pair is outside the ECB's 30 currencies
    (a verdict -- None, and the Yahoo chart stands).

    The bars are ECB's; the headline stays Yahoo's where Yahoo has one. The
    fix is a once-a-day snapshot, so a weekend headline Yahoo quotes live --
    today's 70.266 -- is more current than Friday's fix, and the payload keeps
    Yahoo's name and currency so the page renders the instrument identically.
    Yahoo's *trend* is not kept: it was scored over the fabricated bars, and
    a badge scored on phantom dips is the artifact the reader is looking at.

    Returns None when ECB has nothing (or the wire failed), and the caller
    serves Yahoo's answer -- the same contract `crypto.try_chart` speaks.
    """
    try:
        data = ecb.chart(symbol, span, interval)
    except LookupError:
        return None
    except ecb.EcbError:
        return None
    if yahoo:
        keep = yahoo.get("marketPrice")
        if isinstance(keep, (int, float)) and keep > 0:
            data["marketPrice"] = keep
        # `previousClose` deliberately not kept: it belongs to the same
        # fabricated snapshot the bars do (Yahoo quoted 72.518 against a
        # series that closed 70.475), and a headline change computed from it
        # would show the phantom dip the ECB bars exist to remove. The ECB
        # payload's own `previousClose` -- the second-to-last fix -- stands.
        for field in ("name", "currency", "symbol"):
            if yahoo.get(field) is not None:
                data[field] = yahoo[field]
        # Yahoo's FX hint is often a flat 4; never let it wipe the
        # magnitude-based decimals the ECB bars already chose.
        pts = data.get("points") or []
        if pts:
            data["priceHint"] = crypto.price_hint(pts[-1]["c"])
    return data


def weekend_proxy(card: dict) -> dict:
    """Fill a peso-pair chart's Saturdays and Sundays from Coins.ph's USDC/PHP book.

    The FX week is Monday to Friday, so a USD/PHP chart drawn on a weekend ends
    on Friday's close and shows nothing of the two days since -- which is
    exactly when a Philippine reader looks at the peso. `coinsph.py` supplies
    those two days from the stablecoin's own peso book: the same instrument's
    question ("what is a dollar worth in pesos?") answered by a venue that
    trades through the weekend, at its own price rather than Yahoo's.

    Three rules, all of them the reader's to check against the payload:

    * The bars are the stablecoin's closes, and `weekendProxy.stamps` names every
      one of them, so the page can say whose price a point is instead of letting
      it pass for an interbank close.
    * A weekday is never touched, and a *weekend* day Yahoo drew is replaced --
      that bar carries Friday's close under a Saturday stamp (see `coinsph`),
      which is the gap being filled.
    * An outage is a no-op. Nothing here can turn a working chart into an error,
      and a chart that cannot be filled is still the chart Yahoo drew.

    The badge is re-scored downstream, on the points this returns, so the label
    and the line stay one series (invariant 1). The window is longer for it --
    a three-month FX chart gains about 26 bars -- and that is stated here rather
    than hidden, because a 91-bar window is not a 63-bar one.
    """
    points = card.get("points") or []
    if not points:
        return card
    try:
        filled, stamps, age = coinsph.fill(points)
    except coinsph.CoinsError:
        # On a weekend today's price is Coins.ph's: without it the latest data
        # is not confirmed, so the card is stamped and the page hides it.
        if coinsph.is_weekend(coinsph.manila_day(time.time())):
            return dict(card, cached=True, cacheError="Coins.ph did not answer",
                        weekendOnlyStale=not card.get("cached"))
        return card               # an outage, not a verdict: draw what Yahoo gave
    if not stamps:
        return card

    out = dict(card)
    out["points"] = filled
    # Today's weekend bar is the price now. From an old Coins.ph copy it is
    # not confirmed, so the card is stamped and the page does not draw it.
    now = time.time()
    if stamps[-1] == coinsph.manila_day(now) and age > 2 * coinsph.CACHE_TTL:
        out["weekendOnlyStale"] = not card.get("cached")
        out["cached"] = True
        out["fetchedAt"] = int(now - age)
        out["cacheError"] = "Coins.ph did not answer"
    out["weekendProxy"] = {
        "source": "Coins.ph",
        "pair": "USDC/PHP",
        "stamps": stamps,
        "price": next(p["c"] for p in reversed(filled) if p["t"] == stamps[-1]),
        # Seconds since the stablecoin series was read: a weekend reading is a
        # daily close, so an old copy is reported as old rather than reprinted
        # as this minute's.
        "age": int(age),
    }
    return out


# The one cross whose weekend is composed from Coins.ph's USDC/PHP book.
SYNTHETIC_WEEKEND = {"CNYPHP=X": "CNY"}
# A dollar leg older than this at a weekend bar is not Friday's rate.
LEG_MAX_GAP = 3 * 86400


def cross_weekend_proxy(card: dict, code: str, now: float | None = None) -> dict:
    """A synthetic weekend price for `code`/PHP: pesos per USDC over `code` per USD.

    Coins.ph's USDC/PHP trades all weekend; the dollar leg does not, so each
    weekend bar divides that day's Coins.ph price by the leg's last weekday
    rate. Weekdays are the real cross and are left alone. On a Manila weekend
    a missing input stamps the card `cached`, so the page does not draw
    Friday's price as the latest.
    """
    points = card.get("points") or []
    if not points:
        return card
    now = time.time() if now is None else now
    today = coinsph.manila_day(now)

    def unconfirmed(why: str) -> dict:
        if coinsph.is_weekend(today):
            return dict(card, cached=True, cacheError=why)
        return card

    try:
        filled, stamps, age = coinsph.fill(points, now)
    except coinsph.CoinsError:
        return unconfirmed("Coins.ph did not answer")
    if not stamps:
        return card
    leg = wise.usd_bars(code, now)
    rates = {}
    for day in stamps:
        before = [p for p in leg if p["t"] < day]
        if before and day - before[-1]["t"] <= LEG_MAX_GAP:
            rates[day] = before[-1]
    if stamps[-1] not in rates:
        return unconfirmed(f"No current USD/{code} rate")

    drawn = []
    for point in filled:
        if point["t"] not in stamps:
            drawn.append(point)
        elif point["t"] in rates:
            drawn.append({"t": point["t"],
                          "c": round(point["c"] / rates[point["t"]]["c"], 6)})
    used = [day for day in stamps if day in rates]
    last = used[-1]
    out = dict(card, points=drawn)
    if last == today and age > 2 * coinsph.CACHE_TTL:
        out.update(cached=True, fetchedAt=int(now - age),
                   cacheError="Coins.ph did not answer")
    if drawn[-1]["t"] == last:
        # The card's own figures are Friday's; they follow the drawn bars.
        out["marketPrice"] = drawn[-1]["c"]
        if len(drawn) > 1:
            out["previousClose"] = drawn[-2]["c"]
    out["weekendProxy"] = {
        "source": "Coins.ph",
        "pair": f"USDC/PHP ÷ Wise USD/{code}",
        "stamps": used,
        "price": next(p["c"] for p in reversed(drawn) if p["t"] == last),
        "usdRate": rates[last]["c"],
        "usdRateDay": rates[last]["t"],
        "age": int(age),
    }
    return out


def live_proxy(card: dict, now: float | None = None) -> dict:
    """Use Coins.ph's USDC/PHP price as the peso pair's newest bar while Yahoo is quiet.

    The FX week trades around the clock, but Yahoo's USD/PHP prints thin out
    after Manila's business day: on 2026-12-01 at 02:44 Manila its last print
    was 84 minutes old, so the newest bar -- today's, still forming -- read
    "close" and the page called it settled. It was not; it was a stale print
    of a session still open. Coins.ph's USDC/PHP book was trading at that
    minute, so its price for the same UTC day stands in for the newest bar.

    Only the newest bar, only while Yahoo's regular window is open and its own
    basis is "close", never from a disk copy, and never from a Coins.ph copy
    older than twice its cache life. `liveProxy` names the source and keeps
    Yahoo's figure, so the page says whose price it is (as with the weekend).
    An outage is a no-op: the chart stays what Yahoo drew.
    """
    points = card.get("points") or []
    if not points or card.get("cached"):
        return card
    now = time.time() if now is None else now
    session = card.get("session") or {}
    if not S._within(session.get("regular"), now):
        return card
    last = points[-1]
    today = int(now) // coinsph.DAY * coinsph.DAY
    # Measured 2026-12-01 08:19 Manila: today's FX window had opened at 00:00
    # UTC but Yahoo had not started today's bar, so the chart still ended on
    # yesterday's close and the watchlist read "settled". On a weekday, a
    # Coins.ph price for today stands in as today's newest bar.
    starts_today = (not session.get("coversLastBar")
                    and int(last["t"]) < today
                    and not coinsph.is_weekend(today))
    if not starts_today:
        if not session.get("coversLastBar"):
            return card
        if S.last_bar_basis(card, now) != "close":
            return card
    try:
        bars, age, stale = coinsph.daily()
    except coinsph.CoinsError:
        return card
    if stale or age > 2 * coinsph.CACHE_TTL:
        return card
    day = today if starts_today else int(last["t"]) // coinsph.DAY * coinsph.DAY
    price = bars.get(day)
    if not price or price <= 0:
        return card
    out = dict(card)
    if starts_today:
        out["points"] = points + [{"t": day, "c": float(price)}]
        out["session"] = dict(session, coversLastBar=True)
    else:
        out["points"] = points[:-1] + [dict(last, c=float(price))]
    out["liveProxy"] = {
        "source": "Coins.ph",
        "pair": "USDC/PHP",
        "price": float(price),
        "t": day if starts_today else int(last["t"]),
        "yahooPrice": None if starts_today else last.get("c"),
        "age": int(age),
    }
    return out


# A daily FX series is two feeds when it keeps jumping by more than this and
# coming straight back. Measured 2026-12-01: Yahoo's PKR=X mixes ~276.2
# (the State Bank of Pakistan's 276.41 that day) with ~267.5, a 3.2% gap no
# market traded, and flips between them 30 times in three months.
TWO_FEED_JUMP = 0.02       # one leg of a flip, as a log move
TWO_FEED_BACK = 0.005      # how close the return must land to the bar before
TWO_FEED_LOOK = 6          # bars a flip may take to come back
TWO_FEED_MIN = 8           # flips in the newest TWO_FEED_BARS to call it two feeds
TWO_FEED_BARS = 66         # about three months of weekdays
# Measured on every saved currency chart 2026-12-01: PKR=X and PKRUSD=X count
# 15; no other dollar pair counts more than 3 (IDR=X), most count 0.


def two_feed_flips(points: list) -> int:
    """How many times a series jumps past TWO_FEED_JUMP and comes back.

    A flip is a jump of more than 1.5% that a later bar, within six bars,
    undoes to within 0.5% of the level before it. A real devaluation moves
    once and stays, so it counts nothing; a series stitched from two feeds
    at different levels counts every round trip.
    """
    closes = []
    for p in points or []:
        try:
            c = float(p["c"])
        except (KeyError, TypeError, ValueError):
            continue
        if c > 0:
            closes.append(c)
    flips = 0
    i = 1
    while i < len(closes):
        before = closes[i - 1]
        jump = math.log(closes[i] / before)
        if abs(jump) > TWO_FEED_JUMP:
            for k in range(i + 1, min(len(closes), i + 1 + TWO_FEED_LOOK)):
                if abs(math.log(closes[k] / before)) < TWO_FEED_BACK:
                    flips += 1
                    i = k
                    break
        i += 1
    return flips


def is_two_feed(symbol: str, points: list) -> bool:
    """A dollar pair (`PKR=X`, `USDPKR=X`, `PKRUSD=X`) whose recent bars flip."""
    m = FX_ANY_RE.fullmatch((symbol or "").strip().upper())
    if not m or (len(m.group(1)) == 6 and "USD" not in (m.group(1)[:3], m.group(1)[3:])):
        return False
    return two_feed_flips((points or [])[-TWO_FEED_BARS:]) >= TWO_FEED_MIN


def two_feed_repair(symbol: str, span: str, interval: str, yahoo: dict) -> dict:
    """Yahoo's chart of a two-feed currency, redrawn from TradingView's FX feed.

    Yahoo's line for such a pair is not one market (see TWO_FEED_JUMP), so
    its bars, its badge and possibly its headline are swapped for
    `FX_IDC:USDxxx`, which matched the central bank's fix. A pair quoted
    against the dollar the other way (`PKRUSD=X`) is the dollar pair
    inverted: TradingView's own `FX_IDC:PKRUSD` sat 1% off the fix.
    Yahoo's live price is kept only when it agrees with the clean close.

    Raises LookupError or pse.PseError when TradingView has nothing; the
    caller then keeps Yahoo's chart.
    """
    sym = symbol.strip().upper()
    m = FX_ANY_RE.fullmatch(sym)
    if not m:
        raise LookupError(f"{symbol!r} is not a currency symbol.")
    code = m.group(1)
    invert = (len(code) == 6 and code[3:] == "USD"
              and code[:3] not in S.USD_QUOTED_BASES)
    source = f"{code[:3]}=X" if invert else sym
    clean = tv_fx_chart(source, span, interval)
    if invert:
        flip = lambda rows: [{"t": p["t"], "c": 1.0 / p["c"]}
                             for p in rows if p.get("c")]
        clean["points"] = flip(clean["points"])
        clean["historyTail"] = flip(clean.get("historyTail") or [])
    points = clean["points"]
    last = points[-1]["c"]
    out = dict(yahoo)
    for field in ("barVolumes", "extendedLastBar", "livePrint", "quality"):
        out.pop(field, None)
    live = yahoo.get("marketPrice")
    if not (isinstance(live, (int, float)) and live > 0
            and abs(math.log(live / last)) < TWO_FEED_BACK):
        live = last
    out.update({
        "points": points,
        "historyTail": clean.get("historyTail") or [],
        "previousClose": points[-2]["c"] if len(points) > 1 else last,
        "marketPrice": live,
        "priceHint": crypto.price_hint(last),
        "source": "TradingView (FX_IDC)",
        "twoFeedFixed": True,
    })
    try:
        out["trend"] = trend.classify([p["c"] for p in points])
    except ValueError:
        out["trend"] = None
    return out
