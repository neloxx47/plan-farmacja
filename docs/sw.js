/* Service worker: aplikacja działa offline.
   - plik aplikacji i ikony: z pamięci, w tle odświeżane z sieci
   - harmonogramy (data/*.json): najpierw sieć, bez internetu ostatnia zapisana wersja */
const CACHE = "plan-farmacja-v7";
const SHELL = ["./", "index.html", "manifest.webmanifest",
  "icons/icon-192.png", "icons/icon-512.png", "icons/apple-touch-icon.png", "icons/favicon-64.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function networkFirstData(req) {
  const url = new URL(req.url);
  const key = url.origin + url.pathname;          // bez ?t=... – jedna kopia na plik
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(req, { cache: "no-store" });
    if (res.ok) cache.put(key, res.clone());
    return res;
  } catch (err) {
    const hit = await cache.match(key);
    if (!hit) throw err;
    const h = new Headers(hit.headers);
    h.set("X-Offline", "1");
    return new Response(await hit.blob(), { status: 200, headers: h });
  }
}

async function shellFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req, { ignoreSearch: true });
  const net = fetch(req).then(res => {
    if (res.ok) cache.put(req, res.clone());  // clone przed zwróceniem – OK
    return res;
  }).catch(() => null);
  if (hit) return hit;
  const res = await net;
  if (res) return res;
  return (await cache.match("index.html")) || Response.error();
}

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.includes("/data/") && url.pathname.endsWith(".json")) {
    e.respondWith(networkFirstData(req));
  } else if (req.mode === "navigate") {
    // strona: najpierw sieć (żeby szybko dostać nową wersję), offline – z pamięci
    e.respondWith(fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put("index.html", copy)); }
      return res;
    }).catch(() => caches.match("index.html")));
  } else {
    e.respondWith(shellFirst(req));
  }
});
