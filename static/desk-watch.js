"use strict";

/* Split out of `desk.js` on 2026-12-11; loads right after it. */

/* ---- watchlist chrome: freshness, flags, inbox, stats ------------------ */

function appendFreshnessChip(parent, data, symbol) {
  const f = quoteFreshness(data);
  const chip = document.createElement("span");
  chip.className = "fresh-chip kind-" + f.kind;
  chip.textContent = f.text;
  chip.title = f.title + (data && data.source ? "" : "");
  if (data && data.source) chip.title = f.title;
  // Stale / disk chips open that chart and force a fresh read.
  if ((f.kind === "stale" || f.kind === "disk") && symbol && typeof loadChart === "function") {
    chip.classList.add("is-clickable");
    chip.title = (chip.title || f.title) + " · Click to open and refresh.";
    chip.setAttribute("role", "button");
    chip.tabIndex = 0;
    const go = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      loadChart(symbol);
    };
    chip.addEventListener("click", go);
    chip.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") go(ev);
    });
  }
  parent.append(chip);
  return chip;
}

function appendFlagDot(parent, symbol) {
  const meta = getWatchMeta(symbol);
  if (!meta.flag) return null;
  const dot = document.createElement("span");
  dot.className = "flag-dot flag-" + meta.flag;
  dot.title = "Flag: " + meta.flag;
  dot.setAttribute("aria-hidden", "true");
  parent.append(dot);
  return dot;
}

function drawWatchMetaEditor(symbol) {
  const box = document.getElementById("watchMetaBox");
  if (!box) return;
  if (!symbol) { box.hidden = true; box.textContent = ""; return; }
  // A quiet chart re-read must not wipe a note being typed: the text is
  // saved on "change", which never fires for a field that was removed.
  if (box.dataset.symbol === symbol && box.contains(document.activeElement)) return;
  box.dataset.symbol = symbol;
  const meta = getWatchMeta(symbol);
  box.hidden = false;
  box.textContent = "";
  const head = document.createElement("div");
  head.className = "watch-meta-head";
  head.textContent = "Note & flag · " + symbol;
  const flags = document.createElement("div");
  flags.className = "flag-row";
  flags.setAttribute("role", "group");
  flags.setAttribute("aria-label", "Color flag");
  for (const c of FLAG_COLORS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "flag-btn" + (c ? " flag-" + c : " flag-none") + (meta.flag === c ? " is-on" : "");
    b.title = c || "No flag";
    b.setAttribute("aria-pressed", String(meta.flag === c));
    b.addEventListener("click", () => {
      setWatchMeta(symbol, { flag: c });
      drawWatchMetaEditor(symbol);
      if (typeof drawWatchList === "function") drawWatchList();
    });
    flags.append(b);
  }
  const group = document.createElement("input");
  group.type = "text";
  group.className = "watch-group-input";
  group.placeholder = "Group (e.g. PH, US, crypto)";
  group.value = meta.group;
  group.maxLength = 24;
  group.addEventListener("change", () => {
    setWatchMeta(symbol, { group: group.value.trim() });
    fillGroupFilter();
    if (typeof drawWatchList === "function") drawWatchList();
  });
  const note = document.createElement("textarea");
  note.className = "watch-note-input";
  note.rows = 2;
  note.placeholder = "Why is this on the list?";
  note.value = meta.note;
  note.maxLength = 280;
  note.addEventListener("change", () => {
    setWatchMeta(symbol, { note: note.value.trim() });
  });
  box.append(head, flags, group, note);
}

function fillGroupFilter() {
  const sel = document.getElementById("watchGroupFilter");
  if (!sel) return;
  // Quote ticks call this often; leave an open <select> alone, and skip a
  // rebuild when the group set has not changed.
  if (document.activeElement === sel) return;
  const cur = watchGroupFilter();
  const groups = new Set();
  for (const item of (state.watch || [])) {
    const g = getWatchMeta(item.symbol).group;
    if (g) groups.add(g);
  }
  const sorted = [...groups].sort();
  const sig = sorted.join("\0") + "\0" + cur;
  if (sig === fillGroupFilter.sig && sel.options.length === sorted.length + 1) return;
  fillGroupFilter.sig = sig;
  sel.textContent = "";
  sel.append(new Option("All groups", ""));
  for (const g of sorted) sel.append(new Option(g, g));
  sel.value = groups.has(cur) || cur === "" ? cur : "";
}

function watchItemVisible(item, quote) {
  const g = watchGroupFilter();
  if (g && getWatchMeta(item.symbol).group !== g) return false;
  if (watchInboxMode()) {
    const data = quote && quote.data;
    if (!data || !rowInInbox(data)) return false;
  }
  return true;
}

function drawWatchStats() {
  const box = document.getElementById("watchStats");
  if (!box) return;
  const stats = watchlistPeriodStats(state.watch, state.watchQuotes);
  box.textContent = "";
  const parts = [];
  for (const name of ["1W", "1M"]) {
    const s = stats[name];
    if (!s) continue;
    parts.push(`${name} min ${signedPct(s.min)} · med ${signedPct(s.median)} · max ${signedPct(s.max)} (n=${s.n})`);
  }
  if (typeof watchLabelCounts === "function") {
    const { counts, median, n } = watchLabelCounts(state.watch, state.watchQuotes);
    if (n) {
      parts.push(`▲${counts.bullish} ▼${counts.bearish} ·${counts.neutral}`
        + (Number.isFinite(median) ? ` · day med ${signedPct(median)}` : ""));
    }
  }
  if (!parts.length) { box.hidden = true; return; }
  box.hidden = false;
  box.textContent = parts.join(" · ");
  box.title = "Across watchlist rows with a fresh reading — describes the list now, predicts nothing.";
}

/* ---- six-pack ---------------------------------------------------------- */

function drawSixPack() {
  const wrap = document.getElementById("sixPackWrap");
  const grid = document.getElementById("sixPack");
  const nav = document.getElementById("sixPackNav");
  const pageLabel = document.getElementById("sixPackPageLabel");
  if (!grid) return;
  const syms = loadSixPack();
  grid.textContent = "";
  if (!syms.length) {
    if (wrap) wrap.hidden = true;
    grid.hidden = true;
    if (nav) nav.hidden = true;
    return;
  }
  if (wrap) wrap.hidden = false;
  grid.hidden = false;
  const pages = Math.max(1, Math.ceil(syms.length / SIX_PACK_PAGE));
  let page = typeof sixPackPage === "function" ? sixPackPage() : 0;
  if (page >= pages) page = pages - 1;
  if (typeof setSixPackPage === "function") setSixPackPage(page);
  const start = page * SIX_PACK_PAGE;
  const slice = syms.slice(start, start + SIX_PACK_PAGE);
  for (let i = 0; i < SIX_PACK_PAGE; i++) {
    const slot = document.createElement("div");
    slot.className = "six-slot";
    const sym = slice[i];
    if (!sym) {
      slot.classList.add("is-empty");
      slot.textContent = "Empty";
      grid.append(slot);
      continue;
    }
    const q = state.watchQuotes[sym] || (state.data && state.data.symbol === sym ? { data: state.data, ...quoteSummary(state.data) } : null);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "six-open";
    const top = document.createElement("span");
    top.className = "six-sym";
    top.textContent = sym;
    const mid = document.createElement("span");
    mid.className = "six-price";
    if (q && q.data) mid.textContent = formatPrice(q.price != null ? q.price : q.data.points[q.data.points.length - 1].c, q.data);
    else mid.textContent = "…";
    const tag = document.createElement("span");
    tag.className = "six-tag";
    const t = q && q.data && q.data.trend;
    tag.textContent = t && typeof badgePhrase === "function" ? badgePhrase(t) : "—";
    if (t && t.label) tag.classList.add(t.label);
    btn.append(top, mid, tag);
    btn.addEventListener("click", () => loadChart(sym));
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "six-rm";
    rm.textContent = "×";
    rm.setAttribute("aria-label", "Remove " + sym + " from six-pack");
    rm.addEventListener("click", (ev) => {
      ev.stopPropagation();
      saveSixPack(loadSixPack().filter((s) => s.toUpperCase() !== sym.toUpperCase()));
      drawSixPack();
    });
    slot.append(btn, rm);
    grid.append(slot);
  }
  if (nav && pageLabel) {
    nav.hidden = pages <= 1;
    pageLabel.textContent = `Page ${page + 1} of ${pages}`;
  }
}

function pinToSixPack(symbol) {
  if (!symbol) return;
  const list = loadSixPack();
  const key = symbol.trim().toUpperCase();
  if (list.some((s) => s.toUpperCase() === key)) return;
  if (list.length >= SIX_PACK_CAP) list.shift();
  list.push(symbol.trim());
  saveSixPack(list);
  // Jump to the page that holds the new pin.
  if (typeof setSixPackPage === "function") {
    setSixPackPage(Math.floor((list.length - 1) / SIX_PACK_PAGE));
  }
  drawSixPack();
  if (typeof setStatus === "function") setStatus("Pinned " + symbol + " to the six-pack strip.");
}

/* ---- compare sets + journal -------------------------------------------- */

function renderSavedCompareSets() {
  const box = document.getElementById("compareSets");
  if (!box) return;
  box.textContent = "";
  const sets = loadCompareSets();
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "ghost-btn";
  saveBtn.textContent = "Save this compare";
  saveBtn.title = "Store the chart plus peers as a named set in this browser";
  saveBtn.addEventListener("click", () => {
    if (typeof comparePrimary === "undefined" || !comparePrimary) {
      if (typeof setStatus === "function") setStatus("Open a chart first.", true);
      return;
    }
    const name = window.prompt("Name for this compare set:", comparePrimary.symbol + " set");
    if (!name || !name.trim()) return;
    const symbols = [comparePrimary.symbol];
    if (typeof comparePeers !== "undefined") {
      for (const p of comparePeers) {
        const s = (p.data && p.data.symbol) || p.wanted;
        if (s) symbols.push(s);
      }
    }
    const list = loadCompareSets().filter((s) => s.name !== name.trim());
    list.unshift({ name: name.trim().slice(0, 40), symbols: symbols.slice(0, 6), base: compareBase || null });
    saveCompareSets(list);
    renderSavedCompareSets();
  });
  box.append(saveBtn);
  for (const set of sets) {
    const row = document.createElement("span");
    row.className = "compare-set-row";
    const go = document.createElement("button");
    go.type = "button";
    go.className = "compare-preset";
    go.textContent = set.name;
    go.title = set.symbols.join(", ");
    go.addEventListener("click", async () => {
      const [primary, ...peers] = set.symbols;
      if (!primary) return;
      await loadChart(primary);
      if (typeof comparePeers !== "undefined") {
        comparePeers = [];
        compareBase = set.base || null;
      }
      for (const peer of peers) {
        if (typeof loadComparison === "function") await loadComparison(peer, {
          asBase: set.base && String(set.base).toUpperCase() === String(peer).toUpperCase(),
        });
      }
    });
    const del = document.createElement("button");
    del.type = "button";
    del.className = "watch-io-btn";
    del.textContent = "×";
    del.setAttribute("aria-label", "Delete compare set " + set.name);
    del.addEventListener("click", () => {
      saveCompareSets(loadCompareSets().filter((s) => s.name !== set.name));
      renderSavedCompareSets();
    });
    row.append(go, del);
    box.append(row);
  }
}

async function copyJournal() {
  const text = journalText(state.data);
  if (!text) {
    if (typeof setStatus === "function") setStatus("Load a chart first.", true);
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    if (typeof setStatus === "function") setStatus("Copied journal line to the clipboard.");
  } catch {
    // Fallback: select a hidden textarea
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.append(ta);
    ta.select();
    try { document.execCommand("copy"); setStatus("Copied journal line to the clipboard."); }
    catch { setStatus("Could not copy — select and copy from the console.", true); console.log(text); }
    ta.remove();
  }
}

/* ---- alarm shortcuts --------------------------------------------------- */

function alarmShortcutTargets(data) {
  if (!data || !data.points || data.points.length < 2) return [];
  const pts = data.points.filter((p) => p && Number.isFinite(p.c));
  if (pts.length < 2) return [];
  const last = pts[pts.length - 1].c;
  const closes = pts.map((p) => p.c);
  const hi = Math.max(...closes), lo = Math.min(...closes);
  const mean20 = closes.slice(-20).reduce((a, b) => a + b, 0) / Math.min(20, closes.length);
  return [
    { label: "Last", value: last },
    { label: "3M high", value: hi },
    { label: "3M low", value: lo },
    { label: "20-bar mean", value: mean20 },
  ].filter((t) => Number.isFinite(t.value) && t.value > 0);
}

function drawAlarmShortcuts() {
  const row = document.getElementById("alarmShortcuts");
  if (!row) return;
  row.textContent = "";
  const targets = alarmShortcutTargets(state.data);
  row.hidden = !targets.length;
  for (const t of targets) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "ghost-btn alarm-shortcut";
    b.textContent = t.label;
    b.title = "Set price alarm at " + (typeof formatPrice === "function" ? formatPrice(t.value, state.data) : t.value);
    b.addEventListener("click", () => {
      const input = document.getElementById("alarmPrice");
      if (input) input.value = t.value.toFixed(typeof digitsFor === "function" ? digitsFor(state.data) : 2);
      if (typeof addAlarm === "function" && state.data) {
        try {
          if (typeof Notification !== "undefined" && Notification.permission === "default") Notification.requestPermission();
        } catch {}
        try { if (typeof alarmAudio !== "undefined" && !alarmAudio) alarmAudio = new (window.AudioContext || window.webkitAudioContext)(); } catch {}
        addAlarm(state.data, t.value);
        drawAlarms();
        document.getElementById("alarmNote").textContent = `Alarm set at ${formatPrice(t.value, state.data)}.`;
      }
    });
    row.append(b);
  }
}

/* ---- bind UI ----------------------------------------------------------- */

function bindDesk() {
  const flip = document.getElementById("labelFlipToggle");
  if (flip) {
    flip.checked = labelFlipArmed();
    flip.addEventListener("change", () => {
      setLabelFlipArmed(flip.checked);
      try {
        if (flip.checked && typeof Notification !== "undefined" && Notification.permission === "default") {
          Notification.requestPermission();
        }
      } catch {}
    });
  }
  const inbox = document.getElementById("watchInboxToggle");
  if (inbox) {
    inbox.checked = watchInboxMode();
    inbox.addEventListener("change", () => {
      setWatchInboxMode(inbox.checked);
      if (typeof drawWatchList === "function") drawWatchList();
    });
  }
  const group = document.getElementById("watchGroupFilter");
  if (group) {
    group.addEventListener("change", () => {
      setWatchGroupFilter(group.value);
      if (typeof drawWatchList === "function") drawWatchList();
    });
  }
  const journal = document.getElementById("journalBtn");
  if (journal) journal.addEventListener("click", () => copyJournal());
  const pin = document.getElementById("sixPackPin");
  if (pin) pin.addEventListener("click", () => {
    if (state.data && state.data.symbol) pinToSixPack(state.data.symbol);
  });
  fillGroupFilter();
  renderSavedCompareSets();
  drawSixPack();
  const prev = document.getElementById("sixPackPrev");
  const next = document.getElementById("sixPackNext");
  if (prev) prev.addEventListener("click", () => {
    if (typeof setSixPackPage === "function" && typeof sixPackPage === "function") {
      setSixPackPage(Math.max(0, sixPackPage() - 1));
      drawSixPack();
    }
  });
  if (next) next.addEventListener("click", () => {
    if (typeof setSixPackPage === "function" && typeof sixPackPage === "function") {
      setSixPackPage(sixPackPage() + 1);
      drawSixPack();
    }
  });
  const deskRoot = document.getElementById("morningDesk");
  if (deskRoot && typeof IntersectionObserver === "function") {
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        // While the section is still hidden (before first draw), keep polling —
        // a hidden node reports not intersecting and would starve the refresh.
        if (deskRoot.hidden) { deskInView = true; continue; }
        deskInView = e.isIntersecting;
      }
    }, { rootMargin: "160px 0px" });
    io.observe(deskRoot);
  }
  loadMorningDesk();
  setInterval(() => {
    if (!document.hidden && deskInView) loadMorningDesk();
  }, 15 * 60 * 1000);
}

function deskOnChartDrawn(live) {
  // A live tick (every 30 s while the market trades) only moves the price.
  // The note editor, pinned strip and saved compares do not change with it,
  // and rebuilding the editor mid-tick also threw away what was being typed.
  const sym = state.data && state.data.symbol;
  if (!live) {
    drawWatchMetaEditor(sym);
    renderSavedCompareSets();
  }
  // The pinned strip shows the open chart's price when it is pinned.
  if (!live || (sym && loadSixPack().some((s) => memoKey(s) === memoKey(sym)))) drawSixPack();
  drawAlarmShortcuts();
}

function deskExtrasSig() {
  const parts = [];
  for (const it of (state.watch || [])) {
    const q = state.watchQuotes[it.symbol];
    const d = q && q.data;
    const t = d && d.trend;
    const pts = d && d.points;
    const last = pts && pts.length ? pts[pts.length - 1] : null;
    parts.push([
      it.symbol,
      d && d.fetchedAt,
      t && t.label, t && t.score, t && t.pullback,
      last && last.c,
    ].join(":"));
  }
  if (state.data) {
    const t = state.data.trend || {};
    parts.push(["open", state.data.symbol, t.label, t.score].join(":"));
  }
  try {
    if (typeof loadCompareSets === "function") {
      parts.push("sets:" + loadCompareSets().map((s) => s.name + "/" + (s.symbols || []).join(",")).join("|"));
    }
  } catch (err) { /* localStorage may be blocked */ }
  // Ribbon reads deskSectors; include a light stamp so a sector refresh redraws it.
  if (typeof deskSectors !== "undefined" && deskSectors && deskSectors.rows) {
    parts.push("sec:" + deskSectors.rows.length + ":" + (deskSectors.fetchedAt || deskSectors.note || ""));
  }
  return parts.join("|");
}

function deskOnWatchDrawn() {
  fillGroupFilter();
  drawWatchStats();
  // Rail quote ticks used to rebuild the whole morning desk (health + turns
  // too). The watched strip always refreshes; six-pack / compare / against /
  // ribbon skip when their inputs have not moved.
  drawTriageWatch();
  const sig = deskExtrasSig();
  if (sig === deskOnWatchDrawn.extrasSig) return;
  deskOnWatchDrawn.extrasSig = sig;
  drawSixPack();
  if (typeof drawCompareHealthBoard === "function") drawCompareHealthBoard();
  if (typeof drawAgainstMarketStrip === "function") drawAgainstMarketStrip();
  if (typeof drawMorningRibbon === "function") {
    drawMorningRibbon(deskSectors, { rows: (deskPacket && deskPacket.recentSample) || [] });
  }
}

function deskOnRecent(payload) {
  drawMorningDesk(payload);
}
