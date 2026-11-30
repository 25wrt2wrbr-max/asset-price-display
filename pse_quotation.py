"""Yesterday's PSE quotation report: foreign net, board breadth, block sales.

The exchange posts one PDF after the close,
``documents.pse.com.ph/market_report/<Month> <D>, <YYYY>-EOD.pdf``.
It is a text PDF with a custom font map, so the bytes are read with the
standard library (zlib and the font map inside the file). No new package.

A name that is not in the report is left out. A failed download keeps the
last stored copy and says so. Nothing here changes a trend label.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import defaultdict
from zoneinfo import ZoneInfo

import diskcache
import faults
import sourcestats

SOURCE = "PSE daily quotation report"
BASE = "https://documents.pse.com.ph/market_report/"
KEY = "pse:quotation:v1"
TTL = 6 * 3600
TIMEOUT = 30
LOOKBACK_DAYS = 7
_MANILA = ZoneInfo("Asia/Manila")
_MONTHS = ("January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December")
_TICKER = re.compile(r"^[A-Z][A-Z0-9]{1,7}$")
_DATE = re.compile(
    r"^(January|February|March|April|May|June|July|August|September|"
    r"October|November|December) (\d{1,2}), (\d{4})$")
_lock = threading.Lock()


def report_url(day: dt.date) -> str:
    """The public file name for one session, spaces quoted."""
    name = "%s %d, %d-EOD.pdf" % (_MONTHS[day.month - 1], day.day, day.year)
    return BASE + urllib.parse.quote(name, safe=",")


def _cmap(data: bytes) -> dict[int, str]:
    out: dict[int, str] = {}
    for raw in _streams(data):
        if b"beginbfrange" not in raw:
            continue
        for a, b, c in re.findall(
                rb"<([0-9A-Fa-f]+)><([0-9A-Fa-f]+)><([0-9A-Fa-f]+)>", raw):
            src, end, dst = int(a, 16), int(b, 16), int(c, 16)
            for i, code in enumerate(range(src, end + 1)):
                out[code] = chr(dst + i)
    return out


def _streams(data: bytes):
    for match in re.finditer(rb"stream\r?\n", data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        raw = data[start:end].rstrip(b"\r\n")
        try:
            yield zlib.decompress(raw)
        except zlib.error:
            yield raw


def _decode_hex(text: str, cmap: dict[int, str]) -> str:
    chars = []
    for i in range(0, len(text), 4):
        piece = text[i:i + 4]
        if len(piece) < 4:
            break
        code = int(piece, 16)
        if code not in cmap:
            return ""
        chars.append(cmap[code])
    return "".join(chars)


def pdf_items(data: bytes) -> list[tuple[float, float, str]]:
    """(baseline, x, text) for every drawn string in the quotation PDF."""
    cmap = _cmap(data)
    items: list[tuple[float, float, str]] = []
    for raw in _streams(data):
        if b"Tj" not in raw:
            continue
        x = y = None
        for line in raw.splitlines():
            if line.endswith(b" Td"):
                parts = line.split()
                try:
                    x, y = float(parts[0]), float(parts[1])
                except (ValueError, IndexError):
                    x = y = None
            elif b"Tj" in line and x is not None:
                hexed = re.search(rb"<([0-9A-Fa-f]+)>", line)
                plain = re.search(rb"\((.*)\)Tj", line)
                if hexed:
                    text = _decode_hex(hexed.group(1).decode("ascii"), cmap)
                elif plain:
                    text = plain.group(1).decode("latin1")
                else:
                    continue
                if text.strip():
                    items.append((y, x, text.strip()))
    return items


def _number(text: str) -> float | None:
    raw = (text or "").strip()
    if raw in ("", "-", "—"):
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()").replace(",", "").replace("Php", "").replace("PHP", "")
    raw = raw.strip()
    try:
        value = float(raw)
    except ValueError:
        return None
    return -value if negative else value


def _rows(items: list[tuple[float, float, str]]) -> list[list[tuple[float, str]]]:
    grouped: dict[float, list[tuple[float, str]]] = defaultdict(list)
    for y, x, text in items:
        grouped[round(y, 2)].append((x, text))
    return [sorted(cells) for _, cells in sorted(grouped.items(), reverse=True)]


def parse_items(items: list[tuple[float, float, str]]) -> dict:
    """Positioned strings from one quotation PDF -> the figures the page shows.

    ``names`` is foreign buy minus foreign sell, in pesos, per ticker.
    A dash in that column is left out. ``blocks`` are the crosses listed
    apart from the normal tape.
    """
    date = None
    advances = declines = unchanged = None
    foreign_net = None
    names: dict[str, float] = {}
    blocks: list[dict] = []
    for cells in _rows(items):
        texts = [text for _, text in cells]
        blob = " ".join(texts)
        if date is None:
            for text in texts:
                found = _DATE.match(text)
                if found:
                    month = _MONTHS.index(found.group(1)) + 1
                    date = dt.date(int(found.group(3)), month, int(found.group(2))).isoformat()
        if blob.startswith("NO. OF ADVANCES:"):
            advances = _number(texts[-1])
        elif blob.startswith("NO. OF DECLINES:"):
            declines = _number(texts[-1])
        elif blob.startswith("NO. OF UNCHANGED:"):
            unchanged = _number(texts[-1])
        elif blob.startswith("NET FOREIGN BUYING"):
            foreign_net = _number(texts[-1].replace("PHP", "").strip())
        ticker = next((text for x, text in cells if 110 <= x <= 170 and _TICKER.match(text)), None)
        foreign = next((text for x, text in cells if x >= 500), None)
        if ticker and foreign is not None:
            value = _number(foreign)
            if value is not None:
                names[ticker] = value
        left_x, left = cells[0]
        if (left_x < 90 and _TICKER.match(left) and len(cells) <= 5
                and not any(180 <= x <= 210 for x, _ in cells)):
            numbers = [(x, _number(text)) for x, text in cells[1:]]
            numbers = [(x, n) for x, n in numbers if n is not None]
            if len(numbers) == 3 and any("." in text for _, text in cells[1:]):
                price = next((n for x, n in numbers if x < 200), None)
                volume = next((n for x, n in numbers if 200 <= x < 300), None)
                value = next((n for x, n in numbers if x >= 300), None)
                if None not in (price, volume, value):
                    blocks.append({
                        "symbol": left,
                        "price": price,
                        "volume": volume,
                        "value": value,
                    })
    return {
        "date": date,
        "foreignNet": foreign_net,
        "advances": int(advances) if advances is not None else None,
        "declines": int(declines) if declines is not None else None,
        "unchanged": int(unchanged) if unchanged is not None else None,
        "names": names,
        "blocks": blocks,
    }


def _download(day: dt.date) -> bytes:
    url = report_url(day)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with sourcestats.timed(url):
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read()


def _latest_pdf(today: dt.date | None = None) -> tuple[bytes, dt.date]:
    today = today or dt.datetime.now(_MANILA).date()
    last_error: Exception | None = None
    for age in range(LOOKBACK_DAYS):
        day = today - dt.timedelta(days=age)
        if day.weekday() >= 5:
            continue
        try:
            return _download(day), day
        except Exception as exc:                  # noqa: BLE001 - try the previous session
            last_error = exc
            continue
    raise urllib.error.URLError("no quotation report in the last week (%s)" % last_error)


def snapshot(fresh: bool = False, today: dt.date | None = None) -> dict:
    """The latest stored or downloaded quotation. Never raises for a caller
    that can live with an empty board: a total miss is ``ok: False``."""
    now = time.time()
    with _lock:
        stored = diskcache.load(KEY)
        if stored and not fresh and now - stored[0] < TTL and isinstance(stored[1], dict):
            body = dict(stored[1])
            body["cached"] = False
            body["age"] = int(now - stored[0])
            return body
    try:
        data, _day = _latest_pdf(today)
        parsed = parse_items(pdf_items(data))
        if not parsed.get("date") or parsed.get("foreignNet") is None:
            raise ValueError("quotation report had no foreign total")
    except Exception as exc:                      # noqa: BLE001 - keep the last good copy
        faults.note("pse_quotation.snapshot", exc)
        if stored and isinstance(stored[1], dict):
            body = dict(stored[1])
            body["cached"] = True
            body["age"] = int(now - stored[0])
            return body
        return {"ok": False, "error": "The quotation report did not answer.",
                "source": SOURCE}
    body = {"ok": True, "source": SOURCE, "cached": False, "age": 0, **parsed}
    diskcache.store(KEY, body)
    return body
