/* Sun Walk service worker.
 *  - App shell (page, scripts, styles, icons, data/manifest.json): network-first with a short timeout, falling back to
 *    the cache, so a new push shows up on the next online visit and the app still opens offline.
 *  - Walk network and per-day sun maps (data/*.bin?v=<data_version>): cache-first. They are versioned by URL, so a new
 *    data build is fetched on first use and older copies are dropped. Up to MAX_DAYS day files are kept.
 *  - Map tiles: network-first, falling back to the last copy seen (MAX_TILES), for offline use of viewed areas.
 */
'use strict';
const SHELL = 'sunwalk-shell-v1', DATA = 'sunwalk-data-v1', TILES = 'sunwalk-tiles-v1';
const MAX_DAYS = 40, MAX_TILES = 600, TIMEOUT_MS = 4000;
const SHELL_FILES = ['./', 'index.html', 'css/app.css', 'js/core.js', 'js/app.js', 'vendor/leaflet/leaflet.js',
  'vendor/leaflet/leaflet.css', 'manifest.webmanifest', 'data/manifest.json', 'icons/icon-32.png', 'icons/icon-192.png',
  'icons/icon-512.png', 'icons/apple-touch-icon.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  const keep = new Set([SHELL, DATA, TILES]);
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => !keep.has(k)).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function withTimeout(p, ms) {
  return new Promise((res, rej) => { const t = setTimeout(() => rej(new Error('timeout')), ms); p.then(v => { clearTimeout(t); res(v); }, rej); });
}

async function networkFirst(req, cacheName, key) {
  const cache = await caches.open(cacheName);
  try {
    const r = await withTimeout(fetch(req), TIMEOUT_MS);
    if (r.ok) cache.put(key || req, r.clone());
    return r;
  } catch (err) {
    const hit = await cache.match(key || req, {ignoreSearch: true});
    if (hit) return hit;
    throw err;
  }
}

async function trim(cacheName, max) {
  const cache = await caches.open(cacheName), keys = await cache.keys();
  for (let i = 0; i < keys.length - max; i++) await cache.delete(keys[i]);
}

async function dataFile(req) {
  const cache = await caches.open(DATA);
  const hit = await cache.match(req);
  if (hit) return hit;
  const r = await fetch(req);
  if (r.ok) {
    await cache.put(req, r.clone());
    // drop copies of the same file from older data builds, then cap the number of day files
    const url = new URL(req.url), v = url.searchParams.get('v');
    for (const k of await cache.keys()) {
      const u = new URL(k.url);
      if (u.pathname === url.pathname && u.searchParams.get('v') !== v) await cache.delete(k);
    }
    const days = (await cache.keys()).filter(k => k.url.includes('/data/sun/'));
    for (let i = 0; i < days.length - MAX_DAYS; i++) await cache.delete(days[i]);
  }
  return r;
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.hostname === 'tile.openstreetmap.org') {
    e.respondWith(networkFirst(req, TILES).finally(() => trim(TILES, MAX_TILES)));
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (/\/data\/.*\.bin$/.test(url.pathname)) { e.respondWith(dataFile(req)); return; }
  if (req.mode === 'navigate') {
    e.respondWith(networkFirst(req, SHELL, new URL('index.html', self.registration.scope).href)); return;
  }
  e.respondWith(networkFirst(req, SHELL));
});
