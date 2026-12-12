"""Data-quality checks on a daily series, so a bad feed is flagged, not trusted.

A row or chart built from broken bars should say so beside the verdict. These
checks only *describe* the series; they never change a label, never hide a
row, and never fetch anything. (A series that stopped printing altogether is a
different case, handled by `recent.stale_gap`.)

Each flag is `{"code": ..., "text": ...}`. The codes:

* `bad_price`  -- a close that is zero, negative or not a number.
* `unordered` -- timestamps that repeat or run backwards.
* `gap`       -- two neighbouring bars further apart than `MAX_GAP_DAYS`.
* `jump`      -- one bar moved by more than `JUMP_RATIO` (a split, or a bad print).
* `frozen`    -- the last `FROZEN_RUN` closes are identical.
* `no_volume` -- most of the recent bars carry no volume (only when the market has one).
"""

from __future__ import annotations

import math

import sourcestats

MAX_GAP_DAYS = 10        # holidays and weekends stay well under this
JUMP_RATIO = 0.5         # a single bar moving more than 50%
FROZEN_RUN = 10          # identical closes in a row, newest end of the series
VOLUME_LOOKBACK = 20
VOLUME_MISSING_SHARE = 0.5
DAY = 86_400


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def check(stamps, closes, volumes=None, *, volume: bool = True, source: str | None = None) -> list[dict]:
    """The flags for one series, empty when it looks sound.

    `volume` says whether the market has trading volume at all: a fund or a
    yield has none, and "no volume" is not a defect there.
    """
    flags: list[dict] = []
    n = min(len(stamps or []), len(closes or []))
    if n == 0:
        return flags
    stamps = list(stamps)[:n]
    closes = list(closes)[:n]

    def add(code, text, bars):
        flags.append({"code": code, "text": text, "bars": bars,
                      "stamps": [stamps[i] if _is_number(stamps[i]) else None for i in bars]})

    bad = [i for i, c in enumerate(closes) if not _is_number(c) or c <= 0]
    if bad:
        add("bad_price", "A close is zero, negative or missing", bad)

    unordered = [i for i, t in enumerate(stamps) if not _is_number(t) or
                 (i and _is_number(stamps[i - 1]) and t <= stamps[i - 1])]
    if unordered:
        add("unordered", "Bar dates repeat or run backwards", unordered)
    else:
        gaps = [(i, (stamps[i] - stamps[i - 1]) / DAY) for i in range(1, n)]
        wide = [(i, days) for i, days in gaps if days > MAX_GAP_DAYS]
        if wide:
            add("gap", "A %d-day gap between two bars" % round(max(days for _, days in wide)),
                [i for i, _ in wide])

    good = [(i, c) for i, c in enumerate(closes) if _is_number(c) and c > 0]
    jumps = [(i, abs(b / a - 1)) for (_, a), (i, b) in zip(good, good[1:])
             if abs(b / a - 1) > JUMP_RATIO]
    if jumps:
        add("jump", "One bar moved %.0f%% — a split or a bad print?" %
            (max(r for _, r in jumps) * 100), [i for i, _ in jumps])

    tail = good[-FROZEN_RUN:]
    if len(tail) == FROZEN_RUN and len({c for _, c in tail}) == 1:
        add("frozen", "The last %d closes are identical" % FROZEN_RUN, [i for i, _ in tail])

    if volume and volumes is not None and n >= VOLUME_LOOKBACK:
        window = list(volumes)[:n]
        start = max(0, len(window) - VOLUME_LOOKBACK)
        empty = [i for i in range(start, len(window))
                 if not _is_number(window[i]) or window[i] <= 0]
        if window and len(empty) / (len(window) - start) >= VOLUME_MISSING_SHARE:
            add("no_volume", "Most recent bars carry no volume", empty)
    if source:
        flagged = {i for flag in flags for i in flag["bars"]}
        sourcestats.record(source, checked=n, flagged=len(flagged))
    return flags


def attach(rows, flags_by_key: dict, key: str = "chartSymbol") -> None:
    """Put `quality` on every row whose `key` has flags. Mutates `rows`."""
    for row in rows:
        flags = flags_by_key.get(row.get(key))
        if flags:
            row["quality"] = flags
