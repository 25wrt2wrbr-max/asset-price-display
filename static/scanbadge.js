"use strict";
/* The scan badge above "Recently bullish assets": is the table still filling,
 * or finished? A moving bar while a scan runs, a green tick when it is done,
 * with the time and when the table may change next. Drawn from the server's
 * own flags (pending, phWaiting, nextScanAt), never guessed from the rows. */

function scanClock(ts) {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/* Order matters: a table read from a saved copy at startup is both "cached"
 * and "scanning", and scanning is the news. */
function scanBadgeState(payload, failed) {
  if (failed) {
    return { kind: "warn", glyph: "!", title: "Can't reach the scanner",
      text: "The table may be old. Trying again." };
  }
  const p = payload || {};
  const swept = p.checkedAt || p.fetchedAt;
  const next = p.nextScanAt ? "Next scan about " + scanClock(p.nextScanAt) + "." : "";
  const join = (...parts) => parts.filter(Boolean).join(" ");
  if (p.pending) {
    return { kind: "scanning", glyph: "", title: "Scanning all markets…",
      text: swept ? "Rows below are from " + scanClock(swept) + ". New ones may appear when this ends."
        : "The table fills in when this ends." };
  }
  if (p.error || p.staleError) {
    return { kind: "warn", glyph: "!", title: "Last scan failed",
      text: join(swept ? "Rows below are from " + scanClock(swept) + "." : "", next) };
  }
  if (p.phWaiting) {
    return { kind: "scanning", glyph: "", title: "Almost done…",
      text: join("Waiting for fresh Philippine stocks.", next) };
  }
  if (p.cached || !swept) {
    return { kind: "warn", glyph: "!", title: "Saved copy",
      text: swept ? "Rows below are from " + scanClock(swept) + "." : "No scan has finished yet." };
  }
  const gaps = (p.markets || []).filter((m) => m.state === "offline" || m.missing > 0);
  if (gaps.length) {
    return { kind: "warn", glyph: "!", title: "Scan finished with gaps",
      text: join("Some prices did not arrive: " + gaps.map((m) => m.market).join(", ") + ".", next) };
  }
  return { kind: "done", glyph: "✓", title: "Scan finished — table complete",
    text: join("Finished " + scanClock(swept) + ".", next) };
}

function drawScanBadge(payload, failed) {
  const box = document.getElementById("scanBadge");
  if (!box) return;
  const s = scanBadgeState(payload, failed);
  // Unchanged: leave it alone, so a screen reader is not told twice and the
  // tick does not replay on every poll.
  const sig = [s.kind, s.title, s.text].join("|");
  if (drawScanBadge.sig === sig) return;
  drawScanBadge.sig = sig;
  box.className = "scan-badge is-" + s.kind;
  document.getElementById("scanBadgeIcon").textContent = s.glyph;
  document.getElementById("scanBadgeTitle").textContent = s.title;
  document.getElementById("scanBadgeText").textContent = s.text;
}
