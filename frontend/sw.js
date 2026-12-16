// Service worker: makes the dashboard installable as a mobile app (PWA).
// Live data and login pages are NEVER cached - always fresh from network.
// Only the app icons are cached so the installed app opens fast.
const CACHE = "my-wallets-v1";
const STATIC_ASSETS = [
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/maskable-512.png",
  "/icons/apple-touch-icon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(STATIC_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET") return;
  // API, login and dashboard HTML: network only, never cache live/private data.
  if (url.pathname.startsWith("/api/") || url.pathname === "/" ||
      url.pathname === "/login" || url.pathname.endsWith(".html")) {
    event.respondWith(fetch(event.request));
    return;
  }
  // Icons/manifest: cache first, then network.
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});
