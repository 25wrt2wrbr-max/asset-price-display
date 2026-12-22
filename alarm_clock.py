"""Alarm clock: judge price alarms every minute, with no browser tab needed.

Safari throttles the timers of a hidden tab, so the page alone rings late.
This thread reads each armed and watched symbol and hands the answer to
`notify.observe_chart`, on the same price series the page draws.

Most symbols go through the row warmer's batch fetchers. A symbol whose page
chart comes from another source than the batch goes through `chart_data`
(see `_needs_route`), and `owns` keeps the warmer and the recent sweep
from judging it on a second, different price.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import faults
import moli_client
import netwatch
import notify
import ondo
import phfunds
import pse
import pse_edge
import pse_live
import tv
import warm

import server as S

FIRST_DELAY = 15  # seconds
EVERY = 60  # seconds, start of one pass to the start of the next
MIN_PAUSE = 5  # seconds
WATCH_EVERY = 300  # seconds: watched with no alarm, for trend banners only
ROUTE_WORKERS = 4

_lock = threading.Lock()
_thread: threading.Thread | None = None
_read_at: dict[str, float] = {}
_yahoo_after = 0.0  # no Yahoo batch before this, after a whole chunk failed


def _armed() -> list[str]:
    return [a["symbol"] for a in notify.load_alarms() if not a.get("fired")]


def _needs_route(sym: str, armed: bool, now: float) -> bool:
    """Whether the page reads `sym` from another source than the batch."""
    if pse_edge.is_edge_symbol(sym):
        return True
    if (tv.is_bond_symbol(sym) or phfunds.is_fund_symbol(sym)
            or ondo.is_ondo_symbol(sym)):
        return False
    if pse.is_pse_symbol(sym):
        # During the session the page puts the exchange's live price over the
        # delayed bars. Only an alarm reads the price; the badge does not move.
        return armed and pse_live.in_session(
            dt.datetime.fromtimestamp(now, pse_edge._MANILA))
    # Currencies (Wise, TradingView, weekend prices) and peso prices.
    return sym.endswith("=X") or sym.endswith("PHP")


def owns(symbol: str) -> bool:
    """Whether this thread, and nobody else, judges `symbol`."""
    if _thread is None or not _thread.is_alive():
        return False
    sym = str(symbol or "").strip().upper()
    armed = sym in {s.strip().upper() for s in _armed()}
    return _needs_route(sym, armed, time.time())


def sweeps_skip(symbol: str) -> bool:
    """Armed symbols the recent sweep must not judge: its row price can be
    older, or from another source, than the one read here."""
    if _thread is None or not _thread.is_alive():
        return False
    sym = str(symbol or "").strip().upper()
    return sym in {s.strip().upper() for s in _armed()}


def _resting(sym: str, now: float) -> bool:
    """Read recently enough for a price which cannot be moving."""
    at = _read_at.get(sym)
    if at is None or now - at >= S.ROW_CLOSED_STALE_AFTER:
        return False
    if phfunds.is_fund_symbol(sym):
        return True
    if sym.endswith("PHP") and ":" not in sym:
        return False  # `BTCPHP` is shaped like a US ticker
    if pse_edge.is_edge_symbol(sym):
        sym = "PSE:" + sym.split(":", 1)[1]
    settle = warm.closed_settle(sym, now)
    return settle is not None and at >= settle


def _landed(sym: str, key: str, now: float) -> None:
    _read_at[sym] = now
    S._warm_due[key] = (S._refresh_epoch, now)  # the warmer can skip it


def _batch_pass(queues, now: float) -> None:
    global _yahoo_after
    sent = False
    for name, pairs, batch, size in queues:
        for start in range(0, len(pairs), size):
            yahoo = name == "yahoo"
            if yahoo and (moli_client._yahoo_cooling() or now < _yahoo_after):
                break
            chunk = pairs[start:start + size]
            if sent:
                time.sleep(S.WARM_PACING)
            sent = True
            try:
                outcomes = batch(chunk)
            except Exception as exc:
                faults.note("alarm clock: %s batch" % name, exc)
                if yahoo:
                    _yahoo_after = now + S.WARM_BACKOFF
                    break
                continue
            for key, symbol in chunk:
                if outcomes.get(symbol) == S.WARM_LANDED:
                    _landed(symbol.strip().upper(), key, now)
            if S.WARM_LANDED not in outcomes.values():
                if yahoo:
                    _yahoo_after = now + S.WARM_BACKOFF
                break


def run_pass(now: float | None = None) -> None:
    """Read every due symbol once and let `notify` judge it."""
    if netwatch._watch_online is False:
        return
    now = time.time() if now is None else now
    armed = _armed()
    watch = list(S.union_watchlist())
    armed_set = {s.strip().upper() for s in armed}
    watched = {s.strip().upper() for s in watch}

    bonds, funds, tokens, pses, yahoo, routed = [], [], [], [], [], []
    seen: set[str] = set()
    for symbol in armed + watch:
        sym = str(symbol).strip().upper()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        try:
            if _resting(sym, now):
                continue
            at = _read_at.get(sym)
            if sym not in armed_set and at is not None and now - at < WATCH_EVERY:
                continue
            key = S.chart_key(symbol, S.WARM_SPAN, S.WARM_INTERVAL)
            if _needs_route(sym, sym in armed_set, now):
                routed.append((key, symbol))
                continue
            queue = (bonds if tv.is_bond_symbol(sym)
                     else funds if phfunds.is_fund_symbol(sym)
                     else tokens if ondo.is_ondo_symbol(sym)
                     else pses if pse.is_pse_symbol(sym)
                     else yahoo)
            queue.append((key, symbol))
        except Exception as exc:
            faults.note("alarm clock: symbol", exc)

    def read(item):
        key, symbol = item
        try:
            data = S.chart_data(symbol, S.WARM_SPAN, S.WARM_INTERVAL)
            if data.get("cached"):
                return  # a saved copy is not a reading
            if data.get("delayMinutes") and data.get("type") != "index":
                return  # live PSE read failed: older bars could ring falsely
                # (an index has no live read, so its bars are all there is)
            notify.observe_chart(symbol, data, watched)
            _landed(symbol.strip().upper(), key, now)
        except Exception as exc:
            faults.note("alarm clock: chart", exc)

    pool = ThreadPoolExecutor(ROUTE_WORKERS, thread_name_prefix="alarm-chart")
    pool.map(read, routed)  # side by side with the batches below
    _batch_pass((
        ("Philippine", pses, S._warm_batch_pse, S.WARM_PSE_CHUNK),
        ("bond", bonds, S._warm_batch_bonds, S.BOND_WARM_CHUNK),
        ("fund", funds, S._warm_batch_funds, S.FUND_WARM_CHUNK),
        ("token", tokens, S._warm_batch_tokens, S.FUND_WARM_CHUNK),
        ("yahoo", yahoo, S._warm_batch_yahoo, S.WARM_BATCH),
    ), now)

    pool.shutdown(wait=True)


def _loop() -> None:
    time.sleep(FIRST_DELAY)
    while True:
        started = time.monotonic()
        try:
            run_pass()
        except Exception as exc:  # any kind: the clock must outlive it
            faults.note("alarm clock", exc)
        time.sleep(max(MIN_PAUSE, EVERY - (time.monotonic() - started)))


def start_alarm_clock() -> None:
    """Start the thread once. Does nothing when notifications are off."""
    global _thread
    if not notify.enabled():
        return
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        notify.judged_elsewhere = owns
        notify.swept_elsewhere = sweeps_skip
        _thread = threading.Thread(target=_loop, name="alarm-clock", daemon=True)
        _thread.start()
