// Service worker: opens the page without a network, and shows wicket alerts.

const CACHE = "krikbuzz-ui-v2";
const FILES = ["/", "/style.css", "/manifest.webmanifest", "/fonts/anek-latin.woff2", "/icons/icon.svg", "/icons/icon-192.png",
  ...["account", "alerts", "api", "app", "ask", "chat", "dom", "extras", "feed", "ground", "hero", "match", "predict", "scorecard"]
    .map((name) => `/js/${name}.js`)];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
    .then(() => self.clients.claim()));
});

// Page files: the network first, so updates arrive at once. After 4 seconds (offline, or a server
// that is still waking up) the saved copy is used. The scorecard itself is saved by the page.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")
      || !(FILES.includes(url.pathname) || event.request.mode === "navigate" && url.pathname === "/")) return;
  event.respondWith(fromNetworkOrCache(url.pathname));
});

async function fromNetworkOrCache(path) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(path, { signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error("bad response");
    await cache.put(path, response.clone());
    return response;
  } catch {
    return (await cache.match(path)) ?? Response.error();
  }
}

self.addEventListener("push", (event) => {
  const { body, seq } = event.data.json();
  event.waitUntil(self.registration.showNotification("Wicket!", {
    body, icon: "/icons/icon-192.png", badge: "/icons/badge.png", tag: `wicket-${seq}`,
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const [page] = await self.clients.matchAll({ type: "window" });
    return page ? page.focus() : self.clients.openWindow("/");
  })());
});
