/* Service worker: a launch screen while the server wakes up. docs/DECISIONS.md "PWA".
   It caches only the launch screen and its icon and font, never a page or any data.

   When the app opens with no window of it already open (a launch from the home screen or
   a fresh tab), the page request goes to the network as usual. If no answer has come back
   within LAUNCH_AFTER_MS (a cold start on Vercel), the launch screen is shown instead, and it
   asks for the same page again at once. That second request is answered with the first,
   still in flight, so the server does the work once; the launch screen stays up until the
   real page arrives. Navigation inside the app is never touched. */
const VERSION = "__VERSION__"; // filled in by the /sw.js route from these files' contents
const CACHE = `launch-${VERSION}`;
const SHELL = "/static/launch.html";
const ASSETS = [SHELL, "/static/icons/icon-192.png", "/static/fonts/dm-mono-latin-400-normal.woff2"];
const LAUNCH_AFTER_MS = 450;
const pending = new Map(); // url -> the first answer for a launch that showed the screen

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(ASSETS.map((u) => new Request(u, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("launch-") && k !== CACHE) await caches.delete(k);
    // No navigation preload: it would send the launch screen's second request to the server
    // too, doubling the work (and maybe the cold start) this is meant to hide.
    if (self.registration.navigationPreload) await self.registration.navigationPreload.disable();
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.mode !== "navigate" || req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/auth/") || url.pathname.startsWith("/static/")) return;

  // ?launch-preview shows the launch screen on demand (it moves on by itself after 4 s).
  if (url.searchParams.has("launch-preview")) {
    event.respondWith(caches.match(SHELL).then((r) => r || fetch(req)));
    return;
  }
  // The launch screen asking for its page: hand over the answer already on its way.
  const first = pending.get(req.url);
  if (first) {
    pending.delete(req.url);
    event.respondWith(first.catch(() => fetch(req)));
    return;
  }
  // A page asking for itself again without a pending answer (the worker restarted): no loop.
  if (req.referrer === req.url) return;

  event.respondWith(launch(event));
});

async function launch(event) {
  const req = event.request;
  const network = fetch(req);
  event.waitUntil(network.catch(() => {}));
  // Only a launch gets the screen: if a window of the app is open, this is in-app navigation.
  const open = await self.clients.matchAll({ type: "window" });
  if (open.length) return network;

  let timer;
  const late = new Promise((resolve) => { timer = setTimeout(resolve, LAUNCH_AFTER_MS, null); });
  const quick = await Promise.race([network.catch(() => null), late]);
  clearTimeout(timer);
  if (quick) return quick;

  const shell = await caches.match(SHELL);
  if (!shell) return network;
  pending.set(req.url, network);
  // Forget it if the launch screen never asks (closed straight away).
  setTimeout(() => pending.delete(req.url), 60000);
  return shell;
}
