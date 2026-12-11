"""Where the long-term holdout check stands (see docs/long-term-test.md).

Version 2's thresholds were tuned on bars up to 2026-10-30; later bars were
never seen. The check is due after `DUE` and is run by hand
(`lab/holdout_stability.py --since 2026-10-30`); the run writes
`research/holdout-since-2026-10-30.json`. This module only reads the result
file and the clock; it never runs the check and never touches a label.

States: "waiting" (before DUE, with days left), "due" (on or after DUE with
no result yet), "pass" / "fail" (a result is on disk, judged against the
tuning-era baseline with the tolerances the doc gives).
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
SINCE = "2026-10-30"
DUE = dt.date(2026, 12, 30)
RESULT = ROOT / "research" / f"holdout-since-{SINCE}.json"

# Tuning-era baseline and the tolerances, from docs/long-term-test.md.
BASE_LABELLED = 0.06        # share of windows carrying a label
BASE_CHANGES = 0.9          # label changes per 100 bars
TOL_LABELLED = 0.02         # "within about 2 points"
TOL_CHANGES = 0.3           # "within about 0.3 per 100 bars"


def _read(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


def status(today: dt.date | None = None, result_path=RESULT) -> dict:
    today = today or dt.date.today()
    out = {"since": SINCE, "due": DUE.isoformat(),
           "baseline": {"labelled": BASE_LABELLED, "changes_per_100": BASE_CHANGES}}
    report = _read(result_path)
    held = report.get("holdout") if isinstance(report, dict) else None
    if isinstance(held, dict) and isinstance(held.get("labelled"), (int, float)) \
            and isinstance(held.get("changes_per_100"), (int, float)):
        lab, chg = float(held["labelled"]), float(held["changes_per_100"])
        # A result exactly on a limit counts as within it, on either side
        # (the gap is rounded so float error cannot pick a side).
        ok_lab = round(abs(lab - BASE_LABELLED), 9) <= TOL_LABELLED
        ok_chg = round(abs(chg - BASE_CHANGES), 9) <= TOL_CHANGES
        out.update(state="pass" if ok_lab and ok_chg else "fail",
                   labelled=lab, changesPer100=chg,
                   labelledOk=ok_lab, changesOk=ok_chg,
                   assets=report.get("assets"), windows=held.get("windows"))
        return out
    days = (DUE - today).days
    if days > 0:
        out.update(state="waiting", daysLeft=days)
    else:
        out.update(state="due", daysLeft=0,
                   noNewBars=isinstance(report, dict) and isinstance(report.get("holdout"), str))
    return out
