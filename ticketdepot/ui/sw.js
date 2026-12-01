// Ticketdepot service worker. Two jobs, nothing else:
// 1. When the server can't be reached, show offline.html instead of the browser's error.
// 2. Android "Share → Ticketdepot": catch the shared PDFs (POST /teilen), park them for a
//    moment, and open the app, which imports them through the normal, token-checked API.
// No tickets, lists or API answers are ever cached: the server stays the only copy.
"use strict";

const SHELL = "ticketdepot-shell-v2";  // the offline page, nothing else
const SHARED = "ticketdepot-geteilt";  // shared PDFs, emptied by the page right after import

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.add("/offline.html")));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key !== SHELL && key !== SHARED) await caches.delete(key);
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (event.request.method === "POST" && url.pathname === "/teilen") {
    event.respondWith(receiveShare(event.request));
  } else if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request).catch(() => caches.match("/offline.html")));
  }
});

async function receiveShare(request) {
  const form = await request.formData();
  const cache = await caches.open(SHARED);
  let n = 0;
  for (const file of form.getAll("pdf")) {
    if (!(file instanceof File)) continue;
    const headers = { "Content-Type": file.type || "application/pdf", "X-Dateiname": encodeURIComponent(file.name) };
    await cache.put(`/geteilt/${Date.now()}-${n++}`, new Response(file, { headers }));
  }
  return Response.redirect("/?geteilt=1", 303);
}
