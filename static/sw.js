"use strict";
/* Service worker (2026-12-11). Chrome offers its install window only to a
   page with one. It stores nothing: every request still goes to the server.
   When the server is not running, opening the app shows a short page saying
   so, instead of the browser's own error. Never a saved chart (invariant 6). */

const OFFLINE_PAGE = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Asset Trends</title>
<style>body{font:16px/1.5 -apple-system,system-ui,sans-serif;max-width:32em;margin:15vh auto;padding:0 1em;color:#222;background:#f9f9f7}
@media (prefers-color-scheme:dark){body{color:#eee;background:#0d0d0d}}code{background:rgba(127,127,127,.18);padding:1px 5px;border-radius:4px}</style>
</head><body><h1>The server is not running</h1>
<p>Start it from the project folder with <code>python3 server.py</code>, then reload this window.</p>
<p>No chart is shown until fresh prices arrive.</p></body></html>`;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (ev) => ev.waitUntil(self.clients.claim()));
self.addEventListener("notificationclick", (ev) => {
  const symbol = ev.notification && ev.notification.data && ev.notification.data.symbol;
  ev.notification.close();
  ev.waitUntil((async () => {
    const scope = new URL(self.registration.scope);
    const indexPath = scope.pathname.replace(/\/?$/, "/index.html");
    const isApp = (client) => {
      if (!client || !client.url) return true;
      try {
        const url = new URL(client.url);
        return url.origin === scope.origin
          && (url.pathname === scope.pathname || url.pathname === indexPath);
      } catch { return true; }
    };
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const target = windows.find(isApp);
    if (target) {
      try { await target.focus(); } catch {}
      if (symbol) target.postMessage({ type: "open-chart-symbol", symbol });
      return;
    }
    const url = new URL(self.registration.scope);
    if (symbol) url.searchParams.set("symbol", symbol);
    await self.clients.openWindow(url.href);
  })());
});
self.addEventListener("fetch", (ev) => {
  const req = ev.request;
  if (req.mode !== "navigate" || new URL(req.url).origin !== self.location.origin) return;
  ev.respondWith(fetch(req).catch(() => new Response(OFFLINE_PAGE, {
    status: 200, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  })));
});
