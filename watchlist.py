"""The watchlist the page reports: what the client is looking at, kept for the warmers.

Split out of server.py; behaviour unchanged. See README "Layout".
"""

from __future__ import annotations

import re
import sys
import threading
import time
import bullish
import diskcache

import server as S


# -- what the page declared it is watching ---------------------------------------
#
# The warmer can only keep fresh what it knows to exist, and until now "listed"
# meant "listed by a *source*" -- the leaderboards and the bullish sweep. The
# watchlist is neither: the reader curates it, and it lived in one browser's
# localStorage, so a saved row was invisible to every background thread. The
# reconnect edge refetched the tables and left the user's own symbols at the
# date the page last asked for them -- the one list that matters most to the
# person who made it being the one nothing warms.
#
# So the page now *declares* its list (`POST /api/watch`) and the server keeps
# the durable union of every list ever declared. Union, not last-declaration,
# because the edge belongs to the machine, not to a tab: a server rebooted
# offline, or a weekend with nobody visiting, still knows which symbols the
# reader cares about. Membership is exactly what a list's worth is, so the
# union is right for warming -- a symbol removed months ago costs at most one
# stale chart a quarter-hour, and the page never draws from the union anyway: a
# browser refreshes its own `state.watch` when it sees `/api/health`'s
# `reconnections` counter move, so the two never disagree in front of anyone.
#
# Nothing trusts the declared strings: they are normalised, and reach a fetch
# only through the same `chart_data` a click takes, with `cached`'s single-flight
# in front -- a nonsense symbol costs one upstream lookup and lands nowhere. The
# list itself is **not** capped: the reader's watchlist is their own, and a
# length limit only ever meant "you may keep exactly this many". The declared
# record survives restarts through `diskcache.store_plain`, because a fact the
# server was *told* must not expire like a copy it *fetched*.
#
# The client's side (`index.html`, "staying current without being asked") is
# what keeps the union honest: the list is declared at page load and on every
# save, and re-declared on every `/api/health` poll -- so a symbol added during
# an outage, whose save-time declaration failed, is back on the server within
# 30 seconds of the wire returning.

_watch_lock = threading.Lock()
_watch_union: list[str] = []
_watch_items: list[dict] = []


def _clean_watch_items(value) -> list[dict]:
    """Validate a declared list into normalized `{symbol, name}` dicts.

    Accepts either `{symbol, name}` objects or plain ticker strings (including
    older disk copies saved before names were kept).
    """
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in value:
        if isinstance(item, dict):
            symbol = str(item.get("symbol") or "").strip().upper()
            name = str(item.get("name") or symbol).strip()
        elif isinstance(item, str):
            symbol = item.strip().upper()
            name = symbol
        else:
            continue
        if not symbol or len(symbol) > 32 or symbol in seen:
            continue
        seen.add(symbol)
        entry: dict = {"symbol": symbol, "name": (name or symbol)[:120]}
        if isinstance(item, dict):
            # The "added" baseline the page draws as "Added Nd ago" chips.
            added = item.get("addedAt")
            if isinstance(added, (int, float)) and not isinstance(added, bool) and 0 < added < 1e14:
                entry["addedAt"] = added
                price = item.get("addedPrice")
                if isinstance(price, (int, float)) and not isinstance(price, bool) and 0 < price < 1e15:
                    entry["addedPrice"] = price
                if item.get("addedLabel") in ("bullish", "neutral", "bearish"):
                    entry["addedLabel"] = item["addedLabel"]
        out.append(entry)
    return out


def _clean_watch(value) -> list[str]:
    """Validate a declared list: strings, normalised, de-duplicated.

    A client is an untrusted caller, so every property the warmer depends on
    is enforced here rather than assumed: uppercase, trimmed, short enough to
    be a symbol. Length is deliberately *not* enforced -- the list belongs to
    the reader, and the only remaining bound is the request body's own ceiling
    (`read_json`), which exists to stop a junk body being buffered, not to tell
    someone how many assets they may follow. Order is the browser's -- rows are
    drag-sortable, and the warmer reads the head of the list first -- so it
    survives untouched.
    """
    return [it["symbol"] for it in _clean_watch_items(value)]


def record_watchlist(symbols) -> None:
    """A browser declared `symbols`: replace the stored list and persist it.
    Runs from the route thread; the list swaps whole under the lock, so a
    warmer pass sees either the old world or the new one, never a splice.
    The disk write lives inside the lock too -- outside it, two simultaneous
    declarations could land out of order."""
    global _watch_union, _watch_items
    items = _clean_watch_items(symbols)
    cleaned = [it["symbol"] for it in items]
    with _watch_lock:
        # Unchanged lists (every page load and reconnect re-declares) skip
        # the disk write; memory is still replaced so callers see one path.
        same = items == _watch_items
        _watch_items = items
        _watch_union = cleaned
        if not same:
            diskcache.store_plain(S.WATCHLIST_KEY, _watch_items)


def adopt_watchlist(union) -> None:
    """Re-adopt the durable union at startup (see `main`)."""
    global _watch_union, _watch_items
    items = _clean_watch_items(union)
    cleaned = [it["symbol"] for it in items]
    with _watch_lock:
        _watch_items = items
        _watch_union = cleaned
    if cleaned:
        sys.stderr.write(f"  watchlist: remembering {len(cleaned)} declared symbols\n")


def union_watchlist() -> list[str]:
    """Every symbol ever declared, for the warmer. A copy: the pass iterates
    while a route thread may be swapping the real list."""
    with _watch_lock:
        return list(_watch_union)


def saved_watchlist() -> list[dict]:
    """The saved watchlist entries (`{symbol, name}`) so a new or cleared
    browser can restore them from the local server."""
    with _watch_lock:
        return [dict(it) for it in _watch_items]
