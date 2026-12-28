"""Background macOS notifications, server-synced price alarms, and `/api/digest`.

Because background sweeps (`sweeps.py`) and row warming (`warm.py`) keep
running even with no browser open, the server sees watched trend flips and
price-alarm crossings as soon as fresh data lands. This module:

* Persists browser-declared price alarms (`alarms:v1` via `diskcache.store_plain`)
  so background threads can evaluate crossings and post native macOS Notification
  Center banners (`osascript` using `on run argv` — no string interpolation).
* Tracks the last fresh trend badge per watched symbol (`notify:watch_state:v1`)
  and sends a notification when a watched symbol flips trend (never on first
  observation, and never from cached or stale data).
* Builds `/api/digest` from warm server state without blocking on upstream calls.

Standard library only. Disabled automatically when `APD_NOTIFY=0` or off macOS.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import subprocess
import sys
import threading
import time
from zoneinfo import ZoneInfo

import diskcache
import faults
import flip
import market_days
import reversal
import trend
import tv

_MANILA = ZoneInfo("Asia/Manila")
_PSE_OPEN = dt.time(9, 30)
_PSE_CLOSE = dt.time(15, 15)


def pse_session_status(now: float | None = None) -> dict:
    """Whether the Philippine exchange is in its regular session right now.

    Also ships seconds to the next open or close when that moment is today
    (or the next open day), so the morning ribbon can count down without
    inventing a session calendar of its own.
    """
    here = dt.datetime.fromtimestamp(now if now is not None else time.time(), _MANILA)
    open_day = market_days.pse_open_day(here.date())
    clock = here.time()
    trading = open_day and _PSE_OPEN <= clock < _PSE_CLOSE
    if not open_day:
        state = "holiday" if here.weekday() < 5 else "weekend"
    elif clock < _PSE_OPEN:
        state = "pre-open"
    elif clock < _PSE_CLOSE:
        state = "open"
    else:
        state = "closed"

    seconds_to_open = None
    seconds_to_close = None
    if state == "open":
        close_at = dt.datetime.combine(here.date(), _PSE_CLOSE, _MANILA)
        seconds_to_close = max(0, int((close_at - here).total_seconds()))
    elif state in ("pre-open", "closed", "weekend", "holiday"):
        day = here.date()
        # Next open: later today if pre-open, else walk forward calendar days.
        if state == "pre-open" and open_day:
            open_at = dt.datetime.combine(day, _PSE_OPEN, _MANILA)
        else:
            open_at = None
            for step in range(1, 15):
                cand = day + dt.timedelta(days=step)
                if market_days.pse_open_day(cand):
                    open_at = dt.datetime.combine(cand, _PSE_OPEN, _MANILA)
                    break
        if open_at is not None:
            seconds_to_open = max(0, int((open_at - here).total_seconds()))

    return {
        "state": state,
        "trading": trading,
        "localTime": here.strftime("%H:%M"),
        "date": here.date().isoformat(),
        "secondsToOpen": seconds_to_open,
        "secondsToClose": seconds_to_close,
    }

ALARMS_KEY = "alarms:v1"
HISTORY_KEY = "alarms:history:v1"
WATCH_STATE_KEY = "notify:watch_state:v1:t7"
TREND_CHANGE_NOTIFY_INTERVAL = 24 * 60 * 60

_APPLESCRIPT = (
    "on run argv\n"
    "  set t to item 1 of argv\n"
    "  set sub to item 2 of argv\n"
    "  set body to item 3 of argv\n"
    "  if sub is \"\" then\n"
    "    display notification body with title t\n"
    "  else\n"
    "    display notification body with title t subtitle sub\n"
    "  end if\n"
    "end run"
)

_lock = threading.Lock()
_alarms: list[dict] | None = None
_watch_state: dict[str, dict] | None = None

# Replaced by `alarm_clock`: True for a symbol only it may judge.
judged_elsewhere = lambda _symbol: False
# Also replaced by it: True for a symbol the recent sweep must leave alone.
swept_elsewhere = lambda _symbol: False


def enabled() -> bool:
    """Whether native macOS notifications should fire."""
    flag = os.environ.get("APD_NOTIFY", "").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    return sys.platform == "darwin"


ALARM_SOUND = "/System/Library/Sounds/Glass.aiff"


def _ring_sound(times: int = 3) -> None:
    """Play the alarm chime from the server, so it is heard with the page's
    tab hidden, throttled or closed. Fire and forget; never blocks."""
    if not os.path.exists(ALARM_SOUND):
        return
    try:
        subprocess.Popen(
            ["/bin/sh", "-c", f'for i in $(seq {int(times)}); do afplay "$1"; done', "sh", ALARM_SOUND],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:                  # noqa: BLE001 - best-effort OS hook
        faults.note("notify.sound", exc)


def send(title: str, body: str, subtitle: str = "", alarm: bool = False) -> bool:
    """Post one native macOS Notification Center banner via osascript.

    Arguments are passed through `on run argv`, never interpolated into source.
    Best-effort: failures are noted once and never raise.
    """
    if not enabled():
        return False
    if alarm:
        _ring_sound()
    try:
        res = subprocess.run(
            ["osascript", "-e", _APPLESCRIPT, "--",
             str(title)[:120], str(subtitle)[:120], str(body)[:240]],
            capture_output=True, text=True, timeout=5,
        )
        return res.returncode == 0
    except Exception as exc:                  # noqa: BLE001 - best-effort OS hook
        faults.note("notify.send", exc)
        return False


def _norm_symbol(symbol: str) -> str:
    return str(symbol or "").strip().upper()


def _finite(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def _clean_alarms(items) -> list[dict]:
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        sym = _norm_symbol(raw.get("symbol"))
        try:
            target = float(raw.get("target"))
        except (TypeError, ValueError):
            continue
        if not sym or len(sym) > 32 or not math.isfinite(target):
            continue
        aid = str(raw.get("id") or f"{sym}:{target}")[:64]
        if aid in seen:
            continue
        seen.add(aid)
        last = raw.get("last")
        try:
            last = float(last) if last is not None else None
            if last is not None and not math.isfinite(last):
                last = None
        except (TypeError, ValueError):
            last = None
        fired = raw.get("fired") if isinstance(raw.get("fired"), dict) else None
        close_fields = {}
        flip_trail = raw.get("flipTrail") if raw.get("flipTrail") in ("bullish", "bearish") else None
        if raw.get("onClose") is True or flip_trail:
            after_t = raw.get("afterT")
            close_fields = {
                "onClose": True,
                "side": "below" if raw.get("side") == "below" else "above",
                "afterT": after_t if isinstance(after_t, (int, float))
                and not isinstance(after_t, bool) and math.isfinite(after_t) else None,
            }
            if flip_trail:
                close_fields.update(
                    side="below" if flip_trail == "bullish" else "above",
                    flipTrail=flip_trail)
            else:
                trail, high = _finite(raw.get("trail")), _finite(raw.get("high"))
                if trail is not None and 0 < trail < 1 and high is not None:
                    close_fields.update(side="below", trail=trail, high=high)
                count = raw.get("closeCount")
                if not close_fields.get("trail") and type(count) is int and 2 <= count <= 30:
                    streak = raw.get("streak")
                    close_fields.update(closeCount=count, streak=min(count, max(0, streak)) if type(streak) is int else 0)
        out.append({
            "armedAt": _finite(raw.get("armedAt")) or 0,
            "id": aid,
            "symbol": sym,
            "name": str(raw.get("name") or sym)[:120],
            "target": target,
            "last": last,
            "unit": raw.get("unit"),
            "currency": raw.get("currency"),
            "priceHint": raw.get("priceHint"),
            "created": raw.get("created"),
            "fired": fired,
            "needLabel": raw.get("needLabel")
            if raw.get("needLabel") in ("bullish", "bearish") else None,
            **close_fields,
        })
    return out


def load_alarms() -> list[dict]:
    global _alarms
    with _lock:
        if _alarms is None:
            saved = diskcache.load_plain(ALARMS_KEY)
            _alarms = _clean_alarms(saved)
        return [dict(a) for a in _alarms]


def _rearm_ids(items) -> set[str]:
    """Alarm ids the user asked to arm again. A missing flag is not a request:
    an older tab can still post the list from before the server fired it."""
    if not isinstance(items, list):
        return set()
    ids: set[str] = set()
    for raw in items:
        if isinstance(raw, dict) and raw.get("rearm") is True:
            ids.add(str(raw.get("id") or "")[:64])
    return ids


def alarm_history() -> list[dict]:
    """Read each snapshot separately since one id can fire many times."""
    saved = diskcache.load_plain(HISTORY_KEY)
    if not isinstance(saved, list):
        return []
    return [a for raw in saved[:12] for a in _clean_alarms([raw]) if a["fired"]]


def _archive_replaced(previous, current):
    active = {a["id"] for a in current if a["fired"]}
    removed = [a for a in previous if a.get("fired") and a["id"] not in active]
    if not removed:
        return
    events = {}
    for a in alarm_history() + removed:
        at = _finite(a["fired"].get("at"))
        if at is not None and _finite(a["fired"].get("price")) is not None:
            events[(at, a["id"])] = a
    newest = [events[key] for key in sorted(events, reverse=True)[:12]]
    if newest:
        diskcache.store_plain(HISTORY_KEY, newest)


def save_alarms(items) -> list[dict]:
    """Replace the stored alarm list from the browser.

    A firing the server already recorded is kept when the browser copy is
    still unfired at the same price. That copy is usually a tab that has not
    heard about the firing yet. A `rearm` flag, or a different target, is the
    user setting the alarm again, and the fired flag is cleared.
    """
    global _alarms
    rearm_ids = _rearm_ids(items)
    cleaned = _clean_alarms(items)
    with _lock:
        if _alarms is None:
            _alarms = _clean_alarms(diskcache.load_plain(ALARMS_KEY))
        prior = {a["id"]: a for a in _alarms}
        for a in cleaned:
            old = prior.get(a["id"])
            if old and old.get("armedAt", 0) > a["armedAt"]:
                a.update(old)
                continue
            if old and a["armedAt"] and old.get("armedAt") == a["armedAt"]:
                rearm_ids.discard(a["id"])
            # A trailing level moves by itself, so for one only the gap
            # changing (or a rearm) counts as the user setting it again.
            same_trail = bool(old and a.get("trail") and old.get("trail") == a["trail"])
            same_flip = bool(old and a.get("flipTrail") and old.get("flipTrail") == a["flipTrail"])
            same_dynamic = same_trail or same_flip
            if same_trail and a["id"] not in rearm_ids:
                # A tab behind the server must not lower the level.
                if old.get("fired"):
                    a["target"], a["high"] = old["target"], old["high"]
                else:
                    a["target"] = max(a["target"], old["target"])
                    a["high"] = max(a["high"], old["high"])
            if same_flip and a["id"] not in rearm_ids:
                # The level moves both ways with the flip price. Keep the
                # server's level when this copy is behind the judged close.
                old_after = old.get("afterT")
                new_after = a.get("afterT")
                if old.get("fired") or (old_after is not None and
                        (new_after is None or new_after < old_after)):
                    a["target"] = old["target"]
            if old and old.get("fired") and (
                a["id"] in rearm_ids or (not same_dynamic and old.get("target") != a["target"])
            ):
                a["fired"] = None
            elif not a.get("fired") and old and old.get("fired"):
                a["fired"] = old["fired"]
            if a.get("last") is None and old and old.get("last") is not None:
                a["last"] = old["last"]
            # A close alarm's judged-close mark only moves forward, unless the
            # user armed it again: a tab with an older copy must not make the
            # server judge a day it has already judged.
            if (a.get("onClose") and old and old.get("onClose")
                    and a["id"] not in rearm_ids
                    and (same_dynamic or old.get("target") == a["target"])
                    and old.get("afterT") is not None
                    and (a.get("afterT") is None or a["afterT"] < old["afterT"])):
                a["afterT"] = old["afterT"]
                if old.get("closeCount") == a.get("closeCount") and a.get("closeCount"):
                    a["streak"] = old.get("streak", 0)
        _archive_replaced(_alarms, cleaned)
        _alarms = cleaned
        diskcache.store_plain(ALARMS_KEY, _alarms)
        return [dict(a) for a in _alarms]


def alarm_crossed(prev: float | None, now: float | None, target: float) -> str | None:
    """Exact twin of `static/alarms.js` `alarmCrossed(prev, now, target)`."""
    if prev is None or now is None:
        return None
    if not (math.isfinite(prev) and math.isfinite(now) and math.isfinite(target)):
        return None
    if prev < target and now >= target:
        return "up"
    if prev > target and now <= target:
        return "down"
    return None


def _fmt_price(value: float, unit=None, currency=None, hint=None) -> str:
    digits = 2
    try:
        if hint is not None:
            digits = min(max(int(hint), 0), 6)
    except (TypeError, ValueError):
        pass
    text = f"{value:,.{digits}f}"
    if unit == "%":
        return text + "%"
    if currency:
        return f"{currency} {text}"
    return text


def check_alarms(symbol: str, price: float | None, unit=None, currency=None,
                 label: str | None = None) -> list[dict]:
    """Evaluate armed server-side alarms for `symbol` on a fresh live price."""
    global _alarms
    if price is None or not math.isfinite(price):
        return []
    key = _norm_symbol(symbol)
    triggered: list[dict] = []
    with _lock:
        if _alarms is None:
            _alarms = _clean_alarms(diskcache.load_plain(ALARMS_KEY))
        changed = False
        for a in _alarms:
            if a.get("fired") or _norm_symbol(a["symbol"]) != key:
                continue
            if a.get("onClose"):
                # Judged only on settled closes (check_close_alarms); the
                # live price is kept for the list's "now" figure.
                if a.get("last") != price:
                    a["last"] = price
                    changed = True
                continue
            direction = alarm_crossed(a.get("last"), price, a["target"])
            # Label gate, as in the page: leave `last` alone so a later reading
            # with the right label still counts as a cross.
            if direction and a.get("needLabel") and label != a["needLabel"]:
                continue
            # The same price again changes nothing on disk: only a new price
            # or a firing is worth a write.
            if a.get("last") != price:
                a["last"] = price
                changed = True
            if direction:
                changed = True
                a["fired"] = {"at": int(time.time() * 1000), "price": price, "dir": direction}
                triggered.append(dict(a))
        if changed:
            diskcache.store_plain(ALARMS_KEY, _alarms)
    for a in triggered:
        arrow = "rose to" if a["fired"]["dir"] == "up" else "fell to"
        p_txt = _fmt_price(price, a.get("unit") or unit, a.get("currency") or currency, a.get("priceHint"))
        t_txt = _fmt_price(a["target"], a.get("unit") or unit, a.get("currency") or currency, a.get("priceHint"))
        send(f"Price alarm: {a['symbol']}",
             f"{a['symbol']} {arrow} {p_txt}, crossing {t_txt}.",
             a.get("name") or "", alarm=True)
    return triggered


SETTLED_BASES = ("close", "overnight")
FORMING_BASES = ("live", "pre", "after", "weekend")


def settled_bars(payload: dict) -> list[dict] | None:
    """Exact twin of `static/alarms.js` `settledBars(data)`: the bars whose
    close is settled. The newest bar counts only when it reads as a close."""
    if not isinstance(payload, dict) or payload.get("cached") or payload.get("staleDays") is not None:
        return None
    pts = [p for p in (payload.get("points") or [])
           if isinstance(p, dict) and p.get("t") is not None
           and isinstance(p.get("c"), (int, float)) and math.isfinite(p["c"])]
    if not pts or any(_finite(p["t"]) is None for p in pts):
        return None
    if any(b["t"] <= a["t"] for a, b in zip(pts, pts[1:])):
        return None
    basis = payload.get("lastBarBasis")
    if basis is None:
        # Raw warm payloads have not passed through chart_route, which sets it.
        try:
            import server as S
            basis = S.last_bar_basis(payload)
        except Exception as exc:          # noqa: BLE001 - no word means no call
            faults.note("notify.settled_bars", exc)
            return None
    if basis in SETTLED_BASES:
        return pts
    if basis in FORMING_BASES:
        return pts[:-1]
    return None


def close_meets(side: str | None, close: float, target: float) -> bool:
    """Exact twin of `static/alarms.js` `closeMeets(side, close, target)`."""
    if not (math.isfinite(close) and math.isfinite(target)):
        return False
    return close <= target if side == "below" else close >= target


def check_close_alarms(symbol: str, payload: dict) -> list[dict]:
    """Judge armed close-only alarms for `symbol` on every settled close after
    each alarm's `afterT`. Fires once, on the first close at or past the level."""
    global _alarms
    pts = settled_bars(payload)
    if not pts:
        return []
    key = _norm_symbol(symbol)
    call = payload.get("trend") if isinstance(payload.get("trend"), dict) else {}
    label_now = call.get("label")
    newest = pts[-1]["t"]
    triggered: list[dict] = []
    with _lock:
        if _alarms is None:
            _alarms = _clean_alarms(diskcache.load_plain(ALARMS_KEY))
        changed = False
        for a in _alarms:
            if a.get("fired") or not a.get("onClose") or _norm_symbol(a["symbol"]) != key:
                continue
            after = a.get("afterT")
            if after is None:
                a["afterT"] = newest
                changed = True
                continue
            fresh = [p for p in pts if p["t"] > after]
            if not fresh:
                continue
            gate_ok = not a.get("needLabel") or label_now == a["needLabel"]
            hit = None
            for p in fresh:
                close = float(p["c"])
                if a.get("flipTrail"):
                    base = a["flipTrail"]
                    closes = [float(q["c"]) for q in pts if q["t"] <= p["t"]]
                    lvl = None
                    try:
                        read = reversal.read_for(
                            [q for q in pts if q["t"] <= p["t"]],
                            payload.get("historyTail"), symbol, payload.get("range"))
                        lvl = flip.stop_level(closes, base, read)
                    except Exception as exc:      # noqa: BLE001
                        faults.note("notify.flip_stop", exc)
                    if lvl is not None:
                        a["target"] = lvl
                    met = gate_ok and close_meets(a.get("side"), close, a["target"])
                else:
                    met = gate_ok and (close < a["target"] if a.get("trail")
                                       else close_meets(a.get("side"), close, a["target"]))
                if a.get("closeCount"):
                    a["streak"] = a.get("streak", 0) + 1 if met else 0
                    met = a["streak"] >= a["closeCount"]
                if met:
                    hit = p
                    break
                # Trailing stop: twin of `trailStep` in static/alarms.js.
                if a.get("trail") and close > a["high"]:
                    a["high"] = close
                    a["target"] = max(a["target"], close * (1 - a["trail"]))
            changed = True
            if hit:
                a["afterT"] = hit["t"]
                a["fired"] = {"at": int(time.time() * 1000), "price": float(hit["c"]),
                              "dir": "down" if a.get("side") == "below" else "up",
                              "t": hit["t"], "close": True}
                triggered.append(dict(a))
            else:
                a["afterT"] = newest
        if changed:
            diskcache.store_plain(ALARMS_KEY, _alarms)
    for a in triggered:
        unit, currency = a.get("unit") or payload.get("unit"), a.get("currency") or payload.get("currency")
        p_txt = _fmt_price(a["fired"]["price"], unit, currency, a.get("priceHint"))
        t_txt = _fmt_price(a["target"], unit, currency, a.get("priceHint"))
        where = "at or below" if a.get("side") == "below" else "at or above"
        if a.get("flipTrail"):
            where = "at or below your neutral stop at" if a.get("side") == "below" else "at or above your neutral stop at"
        elif a.get("trail"):
            where = "below your trailing stop"
        send(f"Close alarm: {a['symbol']}",
             f"{a['symbol']} closed the day at {p_txt}, {where} {t_txt}.",
             a.get("name") or "", alarm=True)
    return triggered


def _badge_phrase(trend_call: dict | None, include_lean: bool = True) -> str | None:
    if not isinstance(trend_call, dict):
        return None
    label = trend_call.get("label")
    if label not in ("bullish", "bearish", "neutral"):
        return None
    word = label.capitalize()
    if include_lean and label == "neutral" and trend_call.get("lean") in ("bullish", "bearish"):
        return f"{word} · leaning {trend_call['lean']}"
    if trend_call.get("pullback") and label != "neutral":
        return f"{word}, {'pulling back' if label == 'bullish' else 'bouncing'}"
    return word


def _load_watch_state_locked() -> dict[str, dict]:
    global _watch_state
    if _watch_state is None:
        raw = diskcache.load_plain(WATCH_STATE_KEY)
        _watch_state = dict(raw) if isinstance(raw, dict) else {}
    return _watch_state


def observe_chart(symbol: str, payload: dict, watched: set[str] | None = None) -> None:
    """Inspect a fresh (non-cached, non-stale) chart payload for alarm crossings
    and watched-symbol trend changes."""
    if not isinstance(payload, dict) or payload.get("cached") or payload.get("staleDays") is not None:
        return
    if (payload.get("stale") or 0) > 0:
        return
    pts = payload.get("points") or []
    # Raw warm payloads have not passed through chart_route's stale_gap check.
    if payload.get("source") in ("Yahoo", "Nasdaq") and pts:
        import recent
        stamps = [p["t"] for p in pts if isinstance(p, dict) and p.get("t") is not None]
        if stamps and recent.stale_gap(stamps) is not None:
            return
    last = pts[-1].get("c") if pts and isinstance(pts[-1], dict) else None
    sym = _norm_symbol(payload.get("symbol") or symbol)
    if not sym:
        return
    if isinstance(last, (int, float)) and math.isfinite(last):
        call = payload.get("trend")
        check_alarms(sym, float(last), payload.get("unit"), payload.get("currency"),
                     call.get("label") if isinstance(call, dict) else None)
    check_close_alarms(sym, payload)

    if watched is not None and sym not in watched and _norm_symbol(symbol) not in watched:
        return
    # Notify only on confirmed label / pullback transitions (undecorated leans
    # on raw warm payloads have not passed onset.decorate's steadiness gate).
    phrase = _badge_phrase(payload.get("trend"), include_lean=False)
    if not phrase:
        return
    notify_args = None
    with _lock:
        state = _load_watch_state_locked()
        prev = state.get(sym)
        label = payload["trend"]["label"]
        now = int(time.time())
        notified = prev.get("notifiedTransitions", {}) if isinstance(prev, dict) else {}
        if not isinstance(notified, dict):
            notified = {}
        notified = {
            key: at for key, at in notified.items()
            if isinstance(key, str) and _finite(at) is not None
            and now - at < TREND_CHANGE_NOTIFY_INTERVAL
        }
        if (prev and prev.get("phrase")
                and prev.get("label") in ("bullish", "bearish", "neutral")
                and prev["label"] != label):
            transition = f"{prev['label']}->{label}"
            last_notified = _finite(notified.get(transition))
            if last_notified is None or now - last_notified >= TREND_CHANGE_NOTIFY_INTERVAL:
                notify_args = (
                    f"Trend change: {sym}",
                    f"{prev['phrase']} → {phrase}",
                    payload.get("name") or "",
                )
                notified[transition] = now
        # Written only when the badge changed (or is new): a repeat of the same
        # label is no news, so neither the memory copy nor the file is touched.
        if not prev or prev.get("phrase") != phrase or prev.get("label") != label:
            state[sym] = {"phrase": phrase, "label": label,
                          "price": last, "at": now, "notifiedTransitions": notified}
            diskcache.store_plain(WATCH_STATE_KEY, state)
    if notify_args:
        send(*notify_args)


def observe_recent(payload: dict, watched: list[str] | None = None) -> None:
    """Check armed alarms against fresh prices in a completed recent sweep."""
    if not isinstance(payload, dict) or payload.get("cached"):
        return
    seen: set[str] = set()
    for bucket in ("rows", "bearish", "leaning"):
        for row in payload.get(bucket) or []:
            if not isinstance(row, dict) or row.get("stale"):
                continue
            sym = _norm_symbol(row.get("chartSymbol") or row.get("symbol"))
            price = row.get("price")
            if not sym or sym in seen or not isinstance(price, (int, float)):
                continue
            if judged_elsewhere(sym) or swept_elsewhere(sym):
                continue
            seen.add(sym)
            check_alarms(sym, float(price), "%" if row.get("currency") == "%" else None,
                         row.get("currency"))


def build_digest(server_mod, netwatch_mod) -> dict:
    """Compact non-blocking summary for `/api/digest` (Shortcuts / menu bar)."""
    rec = server_mod.recent_state()
    health = rec.get("health") or []
    watch_items = server_mod.saved_watchlist()
    watch_out = []
    for item in watch_items:
        sym = item["symbol"]
        key = server_mod.chart_key(sym, server_mod.WARM_SPAN, server_mod.WARM_INTERVAL)
        saved = diskcache.load(key)
        chart = saved[1] if saved and isinstance(saved[1], dict) else None
        pts = (chart.get("points") or []) if chart else []
        try:
            if pts and chart.get("staleDays") is None:
                closes = [point["c"] for point in pts]
                trend_call = trend.classify(closes)
                trend_call = reversal.apply(
                    trend_call, *reversal.series(pts, chart.get("historyTail")),
                    sym, server_mod.WARM_SPAN)
            else:
                trend_call = None
        except (KeyError, TypeError, ValueError) as exc:
            faults.note("digest trend", exc)
            trend_call = None
        if trend_call and chart.get("yieldSeries"):
            trend_call = tv.bond_price_call(trend_call)
        try:
            first_c = (pts[0].get("c") if len(pts) > 1 and isinstance(pts[0], dict)
                       and isinstance(pts[0].get("c"), (int, float)) else None)
            last_c = (pts[-1].get("c") if pts and isinstance(pts[-1], dict)
                      and isinstance(pts[-1].get("c"), (int, float)) else None)
        except (AttributeError, TypeError):
            first_c = last_c = None
        pct = round((last_c / first_c - 1) * 100, 2) if first_c and last_c else None
        watch_out.append({
            "symbol": sym,
            "name": item.get("name") or (chart.get("name") if chart else sym),
            "label": trend_call.get("label") if isinstance(trend_call, dict) else None,
            "phrase": _badge_phrase(trend_call),
            "price": last_c,
            "currency": chart.get("currency") if chart else None,
            "change3mPct": pct,
        })

    # Fresh turns: rows whose onset equals the newest bar for their market.
    fresh_turns = []
    for direction, key in (("bullish", "rows"), ("bearish", "bearish")):
        bucket = rec.get(key) or []
        latest_by_mkt: dict[str, int] = {}
        for r in bucket:
            m = r.get("market") or ""
            latest_by_mkt[m] = max(latest_by_mkt.get(m, 0), int(r.get("last") or 0))
        for r in bucket:
            m = r.get("market") or ""
            if r.get("since") and r.get("since") == latest_by_mkt.get(m):
                fresh_turns.append({
                    "symbol": r.get("chartSymbol") or r.get("symbol"),
                    "ticker": r.get("ticker") or r.get("symbol"),
                    "market": m,
                    "direction": direction,
                    "price": r.get("price"),
                    "currency": r.get("currency"),
                })

    all_alarms = load_alarms()
    fired_alarms = [a for a in all_alarms if a.get("fired")]
    armed_alarms = [a for a in all_alarms if not a.get("fired")]
    pse = pse_session_status()
    markets = rec.get("markets") or []
    market_lines = []
    for m in markets:
        if not isinstance(m, dict):
            continue
        state = m.get("state") or "?"
        market_lines.append({
            "market": m.get("market"),
            "state": state,
            "detail": m.get("detail"),
            "scanned": m.get("scanned"),
            "missing": m.get("missing"),
            "fallback": m.get("fallback"),
            "via": m.get("via"),
        })

    # Alarm levels that are PHP-priced, for peso desk checklists.
    peso_alarms = []
    for a in all_alarms:
        if a.get("currency") == "PHP" or str(a.get("symbol") or "").upper().startswith("PSE:"):
            peso_alarms.append({
                "symbol": a.get("symbol"),
                "target": a.get("target"),
                "fired": bool(a.get("fired")),
                "needLabel": a.get("needLabel") or None,
            })

    health_bits = [f"{m['market']}: {m['bullish']}▲ {m['bearish']}▼" for m in health[:4]]
    watch_bull = sum(1 for w in watch_out if w["label"] == "bullish")
    watch_bear = sum(1 for w in watch_out if w["label"] == "bearish")
    parts = []
    parts.append(f"PSE {pse['state']} ({pse['localTime']} Manila)")
    if health_bits:
        parts.append(" · ".join(health_bits))
    if watch_out:
        parts.append(f"Watchlist ({len(watch_out)}): {watch_bull}▲ {watch_bear}▼")
    if fresh_turns:
        parts.append(f"{len(fresh_turns)} fresh turn{'s' if len(fresh_turns) != 1 else ''}")
    if fired_alarms:
        parts.append(f"{len(fired_alarms)} alarm{'s' if len(fired_alarms) != 1 else ''} fired")
    degraded = [m for m in market_lines if m.get("state") in ("offline", "partial", "fallback")]
    if degraded:
        parts.append(
            "degraded: " + ", ".join(f"{m['market']} {m['state']}" for m in degraded[:4])
        )

    digest = {
        "ok": True,
        "generatedAt": int(time.time()),
        "online": netwatch_mod._watch_online,
        "summary": " | ".join(parts) if parts else "No sweep data yet",
        "pseSession": pse,
        "markets": market_lines,
        "marketHealth": health,
        "watchlist": watch_out,
        "freshTurns": fresh_turns[:25],
        "alarms": {
            "armed": len(armed_alarms),
            "fired": fired_alarms,
            "peso": peso_alarms,
        },
    }
    try:
        import deskpack
        deskpack.enrich_digest(digest, server_mod)
    except Exception as exc:
        faults.note("notify.build_digest.deskpack", exc)
    return digest


def digest_text(digest: dict) -> str:
    """Plain-text rendering for `/api/digest?format=text`."""
    lines = [digest.get("summary") or "No sweep data yet"]
    pse = digest.get("pseSession") or {}
    if pse:
        lines.append(
            f"PSE session: {pse.get('state')} at {pse.get('localTime')} Manila"
            f" ({pse.get('date')})"
        )
    markets = digest.get("markets") or []
    if markets:
        lines.append(
            "Markets: "
            + ", ".join(f"{m.get('market')}={m.get('state')}" for m in markets)
        )
    if digest.get("freshTurns"):
        top = ", ".join(
            f"{t['ticker']} ({'▲' if t['direction'] == 'bullish' else '▼'} {t['market']})"
            for t in digest["freshTurns"][:8]
        )
        lines.append("Fresh turns: " + top)
    if digest.get("watchlist"):
        wl = ", ".join(
            f"{w['symbol']} {w['phrase'] or '—'}"
            for w in digest["watchlist"][:10]
        )
        lines.append("Watchlist: " + wl)
    peso = (digest.get("alarms") or {}).get("peso") or []
    if peso:
        lines.append(
            "Peso alarms: "
            + ", ".join(
                f"{a['symbol']} @ {a['target']}"
                + (" (fired)" if a.get("fired") else "")
                for a in peso[:8]
            )
        )
    if digest.get("alarms", {}).get("fired"):
        al = ", ".join(f"{a['symbol']} @ {a['target']}" for a in digest["alarms"]["fired"])
        lines.append("Fired alarms: " + al)
    return "\n".join(lines) + "\n"


def build_packet(server_mod, netwatch_mod) -> dict:
    """Disk-only morning bundle for `/api/packet` — never triggers a fetch."""
    digest = build_digest(server_mod, netwatch_mod)
    rec = server_mod.recent_state()
    rows = list(rec.get("rows") or [])[:40]
    lean = list(rec.get("leaning") or [])[:20]
    bear = list(rec.get("bearish") or [])[:20]
    # Strip heavy sparks from the packet copy.
    slim = []
    for r in rows + lean + bear:
        if not isinstance(r, dict):
            continue
        slim.append({
            "symbol": r.get("chartSymbol") or r.get("symbol"),
            "ticker": r.get("ticker") or r.get("symbol"),
            "market": r.get("market"),
            "label": (r.get("trend") or {}).get("label") if isinstance(r.get("trend"), dict)
                     else r.get("label"),
            "since": r.get("since"),
            "price": r.get("price"),
            "currency": r.get("currency"),
            "direction": r.get("direction"),
        })
    return {
        "ok": True,
        "fromDisk": True,
        "generatedAt": int(time.time()),
        "online": netwatch_mod._watch_online,
        "digest": digest,
        "recentSample": slim,
        "note": "Assembled from the last sweep and disk chart copies. No upstream read.",
    }
