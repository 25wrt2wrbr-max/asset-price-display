"""One bullish list per chart range: 1mo, 6mo, 1y, 2y and 5y (2027-01-01).

The main table (`recent.py`) is the three-month list. The reader asked for a
separate list for each range, so this module runs the same scan again with each
range's own window and rule: what `chart_route.chart_data` uses when that range
is picked on the chart. A row and the chart its click opens agree.

It runs on its own thread, after each main scan, so the main table never waits
for it. Each list is published the moment it is ready. One download serves all
the ranges: the main scan's fresh US year, ten-year US bars read once a day
(`deepbars`), and one long read each for Philippine stocks, coins and bonds.

A name whose history starts after the range does is left out and counted: a
stock listed four months ago has no one-year trend.
"""

from __future__ import annotations

import threading
import time
from array import array
from bisect import bisect_left

import bullish
import crypto
import deepbars
import diskcache
import faults
import ondolist
import ondopeso
import onset as onset_module
import pse
import rates
import recent
import reversal
import tv

import server as S

RANGES = ("1mo", "6mo", "1y", "2y", "5y")
KEY = "recent:range:v1:t7:"
WORDS = {"1mo": "one-month", "6mo": "six-month", "1y": "one-year",
         "2y": "two-year", "5y": "five-year"}
YAHOO_MONTHS = {"1y": 12, "2y": 24, "5y": 60, "10y": 120}
SPARK_POINTS = 48       # the line is 44 pixels wide

_lock = threading.Lock()
_state: dict[str, dict] = {}        # span -> payload
_running: set[str] = set()          # ranges this pass has still to publish
_errors: dict[str, str] = {}
_wake = threading.Event()
_job: dict = {}
_thread: threading.Thread | None = None


def thin(closes: list | None, limit: int = SPARK_POINTS) -> list | None:
    """Fewer points for a small line. The first, last, highest and lowest
    stay, so the line and the high/low tag read as before."""
    if not closes or len(closes) <= limit:
        return closes
    last = len(closes) - 1
    keep = {round(i * last / (limit - 3)) for i in range(limit - 2)}
    keep |= {0, last, closes.index(max(closes)), closes.index(min(closes))}
    return [closes[i] for i in sorted(keep)]


class Bars:
    """The bars one pass reads once and every range shares."""

    def __init__(self, us_year: dict):
        self.us_year = us_year
        self.long: dict[str, tuple] = {}
        self.ph = None
        self.bonds: dict = {}
        self.coins: dict = {}

    def read_ph(self) -> None:
        self.ph = bullish.fetch(pse.MAX_BARS)

    def read_bonds(self) -> None:
        self.bonds = tv.histories(list(tv.SYMBOLS),
                                  count=tv._daily_count(pse.RANGE_DAYS["5y"]))

    def read_long(self) -> None:
        """Ten years for every US name, with the fresh year laid on top."""
        names = list(self.us_year)
        deepbars.refresh(names, S.moli_batch_get, S.chart_key)
        misfit = [name for name in names if not self._join(name)]
        # A split or a corrected close: read these once more.
        misfit = [name for name in misfit if deepbars.get(name) is not None]
        if misfit:
            deepbars.refresh(misfit, S.moli_batch_get, S.chart_key, force=True)
            for name in misfit:
                self._join(name)

    def _join(self, name: str) -> bool:
        got = deepbars.joined(name, self.us_year[name])
        if got is None:
            return False
        self.long[name] = (array("q", got[0]), array("d", got[1]))
        return True

    def us(self, span: str):
        """The `fetch_us_bars` stand-in for one range, as deep as its chart."""
        if span == "1mo":
            return lambda symbols: {s: self.us_year[s] for s in symbols if s in self.us_year}
        cutoff = onset_module.months_back(int(time.time()),
                                          YAHOO_MONTHS[S.FETCH_SPAN[span]])

        def fetch(symbols):
            out = {}
            for symbol in symbols:
                held = self.long.get(symbol)
                if held is None:
                    continue                 # counted as missing, never judged
                stamps, closes = held
                at = bisect_left(stamps, cutoff)
                year = self.us_year[symbol]
                volumes = [None] * len(stamps)
                size = min(len(year[2]), len(stamps))
                volumes[len(stamps) - size:] = list(year[2])[-size:]
                out[symbol] = (list(stamps[at:]), list(closes[at:]), volumes[at:],
                               year[3] if len(year) > 3 else {})
            return out

        return fetch

    def coin(self, symbol: str, span: str) -> dict:
        """One coin's bars, cut to the depth its chart of this range reads."""
        held = self.coins.get(symbol)
        if held is None:
            try:
                chart = crypto.chart(symbol, "5y", "1d")
                points = list(chart.get("historyTail") or []) + [
                    {"t": p["t"], "c": p["c"], "v": v}
                    for p, v in zip(chart["points"], chart["volumes"])]
                held = {k: chart.get(k) for k in ("symbol", "priceHint", "source")}
                held["bars"] = points
            except crypto.CryptoError as exc:
                held = exc
            self.coins[symbol] = held
        if isinstance(held, Exception):
            raise held
        depth = max(recent.span_months(span) * 31 + onset_module.LEAN_HOLD_BARS,
                    reversal.LOOKBACK[span] + 5)
        bars = held["bars"][-depth:]
        return {**held, "points": bars, "volumes": [b.get("v") for b in bars]}


def build(span: str, bars: Bars, shelf: dict | None) -> dict:
    """One range's list, from bars already in hand."""
    ph = bullish.scan(span=span, fetched=bars.ph) if bars.ph else {}
    out = recent.scan(
        ph_sweep_rows=ph.get("rows") or [], fetch_us_bars=bars.us(span),
        ph_sweep_bearish=ph.get("bearish"), ondo_shelf=shelf,
        ph_sweep_stats={"universe": ph.get("universe"),
                        "kinds": ph.get("kinds") or {},
                        "missing": (ph.get("missing") or []) + (ph.get("short") or []),
                        "edge": ph.get("edge") or []},
        span=span, coin_chart=bars.coin, bond_bars=bars.bonds)
    stats = out["stats"]
    if not bars.ph:
        out["errors"]["Philippines"] = "the Philippine prices did not arrive"
    short = len(ph.get("short") or []) + sum(
        len(leg.get("short") or []) for leg in stats.values())
    missing = len(ph.get("missing") or []) + sum(
        len(leg.get("missing") or []) for name, leg in stats.items()
        if name != "Philippines")
    judged = sum(entry["judged"] for entry in out["health"])
    # Bullish names under the peso floor; the scan's own count adds bearish ones.
    hidden = len(ph.get("rows") or []) - sum(
        row.get("market") == "Philippines" for row in out["rows"])
    for row in out["rows"]:
        row["windowBars"] = len(row.get("spark") or [])
        row["spark"] = thin(row.get("spark"))
        row["sparkVol"] = None
    payload = {"label": "Recently bullish assets", "span": span, "rows": out["rows"],
               "fx": out["fx"], "errors": out["errors"], "error": None,
               "judged": judged, "short": short, "missing": missing,
               "hidden": max(0, hidden),
               "checkedAt": int(time.time())}
    payload["note"] = summarize(payload)
    return payload


def summarize(payload: dict) -> str:
    word = WORDS[payload["span"]]
    count = len(payload["rows"])
    parts = [f"{count} bullish on the {word} chart", f"{payload['judged']} checked"]
    if payload["short"]:
        parts.append(f"{payload['short']} left out, their price history is "
                     f"shorter than the {word} range")
    if payload["missing"]:
        parts.append(f"{payload['missing']} did not answer")
    if payload["hidden"]:
        parts.append(f"{payload['hidden']} Philippine names under "
                     f"₱{recent.MIN_TURNOVER_PHP:,} average volume hidden")
    parts += [f"{market} unavailable" for market in payload["errors"]]
    return " · ".join(parts)


def _yield_to_main(limit: float = 90) -> None:
    """Let a running main scan finish first; it is the one on screen."""
    deadline = time.monotonic() + limit
    while S._recent_state["running"] and time.monotonic() < deadline:
        time.sleep(0.5)


def run_pass(us_year: dict, shelf: dict | None) -> None:
    """Build and publish every range, the quickest first."""
    bars = Bars(us_year)
    with _lock:
        _running.update(RANGES)

    def attempt(what, step):
        try:
            step()
        except Exception as exc:            # noqa: BLE001 - other markets go on
            faults.note("range bars " + what, exc)

    try:
        attempt("Philippines", bars.read_ph)
        attempt("bonds", bars.read_bonds)
        for span in RANGES:
            _yield_to_main()
            if span == "6mo":
                attempt("US history", bars.read_long)
            try:
                payload = build(span, bars, shelf)
                diskcache.store(KEY + span, payload)
                with _lock:
                    _state[span] = payload
                    _errors.pop(span, None)
            except Exception as exc:        # noqa: BLE001 - the last list stands
                faults.note("range list " + span, exc)
                with _lock:
                    _errors[span] = str(exc) or type(exc).__name__
            with _lock:
                _running.discard(span)
        ondopeso.save_ratios()
    finally:
        with _lock:
            _running.clear()


def request(us_year: dict, shelf: dict | None) -> None:
    """The main scan landed: build the other ranges from its bars."""
    with _lock:
        _job.update(us=us_year, shelf=shelf)
    _wake.set()


def _loop() -> None:
    while True:
        _wake.wait()
        _wake.clear()
        with _lock:
            job = dict(_job)
            _job.clear()
        if job:
            try:
                run_pass(job["us"], job["shelf"])
            except Exception as exc:        # noqa: BLE001 - the thread must live
                faults.note("range pass", exc)


def seed() -> None:
    """Show the lists saved by an earlier run until fresh ones land."""
    for span in RANGES:
        saved = diskcache.load(KEY + span)
        if saved and isinstance(saved[1], dict) and saved[1].get("span") == span:
            with _lock:
                _state.setdefault(span, {**saved[1], "cached": True,
                                         "fetchedAt": int(saved[0])})


def start() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    seed()
    _thread = threading.Thread(target=_loop, name="range-lists", daemon=True)
    _thread.start()


def state(span: str) -> dict:
    """The newest list for one range, or a stand-in when none has landed."""
    with _lock:
        payload = _state.get(span)
        running = span in _running or _wake.is_set()
        error = _errors.get(span)
    if payload is None:
        return {"label": "Recently bullish assets", "span": span, "rows": [],
                "errors": {}, "pending": error is None, "error": None,
                "staleError": error}
    return {**payload, "pending": running, "staleError": error}
