// End-to-end check of the static site's JavaScript in node (no browser available in the build sandbox).
//
// Serves site/ through a fetch shim (a static file server without a port: local port binding is blocked here),
// stubs the DOM and the parts of Leaflet the page uses, runs the real site/sw.js against an in-memory Cache API,
// and drives the page: load -> locate -> tap destination -> plan -> switch option -> switch day -> go offline ->
// reload -> plan again on the cached day -> an uncached day fails cleanly.
//
// usage: node tests/js/page_smoke.js   (exit code 0 = all checks passed; prints a JSON report)
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SITE = path.join(__dirname, '..', '..', 'site');
const BASE = 'https://example.github.io/sun-walk/';
const report = {checks: [], timings: {}};
let failures = 0;
function check(name, ok, detail) {
  report.checks.push({name, ok: !!ok, detail});
  if (!ok) { failures++; console.error('FAIL', name, detail || ''); }
}

// ------------------------------------------------------------------ "network": static file server + offline switch
const net = {offline: false, requests: []};
async function networkFetch(input) {
  const url = new URL(typeof input === 'string' ? input : input.url, BASE);
  net.requests.push(url.href);
  if (net.offline) throw new TypeError('Failed to fetch (offline)');
  if (url.hostname === 'tile.openstreetmap.org') return new Response(new Uint8Array([137, 80, 78, 71]), {status: 200});
  if (!url.href.startsWith(BASE)) return new Response('not found', {status: 404});
  let rel = decodeURIComponent(url.pathname.slice(new URL(BASE).pathname.length)) || 'index.html';
  if (rel.endsWith('/')) rel += 'index.html';
  const f = path.join(SITE, rel);
  if (!f.startsWith(SITE) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) return new Response('not found', {status: 404});
  return new Response(fs.readFileSync(f), {status: 200});
}

// ------------------------------------------------------------------ service worker in its own context
function makeCaches() {
  const store = new Map();
  const key = k => (typeof k === 'string' ? new URL(k, BASE).href : k.url);
  class Cache {
    constructor() { this.m = new Map(); }
    async put(k, r) { this.m.set(key(k), {body: await r.arrayBuffer(), status: r.status}); }
    async match(k, o = {}) {
      const u = key(k);
      let e = this.m.get(u);
      if (!e && o.ignoreSearch) { const b = u.split('?')[0]; for (const [kk, v] of this.m) if (kk.split('?')[0] === b) { e = v; break; } }
      return e ? new Response(e.body.slice(0), {status: e.status}) : undefined;
    }
    async keys() { return [...this.m.keys()].map(u => ({url: u})); }
    async delete(k) { return this.m.delete(key(k)); }
    async addAll(list) { for (const u of list) { const r = await networkFetch(new URL(u, BASE).href); if (!r.ok) throw new Error('addAll ' + u); await this.put(u, r); } }
  }
  return {
    store,
    async open(n) { if (!store.has(n)) store.set(n, new Cache()); return store.get(n); },
    async keys() { return [...store.keys()]; },
    async delete(n) { return store.delete(n); },
  };
}

function startServiceWorker(caches) {
  const listeners = {};
  const ctx = {
    self: null, caches, fetch: networkFetch, URL, Response, Promise, setTimeout, clearTimeout, console,
  };
  ctx.self = {addEventListener: (t, f) => { listeners[t] = f; }, skipWaiting: async () => {},
              clients: {claim: async () => {}}, registration: {scope: BASE}, location: {origin: new URL(BASE).origin}};
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(SITE, 'sw.js'), 'utf8'), ctx, {filename: 'sw.js'});
  const run = async (type, ev) => { let p; ev.waitUntil = x => { p = x; }; listeners[type](ev); await p; };
  return {
    async install() { await run('install', {}); await run('activate', {}); },
    async fetch(input, mode) {
      const url = new URL(typeof input === 'string' ? input : input.url, BASE).href;
      const request = {url, method: 'GET', mode: mode || 'cors'};
      let resp = null;
      listeners.fetch({request, respondWith: p => { resp = p; }});
      return resp ? resp : networkFetch(url);
    },
  };
}

// ------------------------------------------------------------------ DOM + Leaflet stubs
function makeEl(id) {
  const el = {id, value: '', innerHTML: '', textContent: '', hidden: false, checked: false, dataset: {}, style: {},
    _attrs: {}, _cls: new Set(), _ev: {},
    classList: {toggle(c, on) { const v = on === undefined ? !el._cls.has(c) : on; v ? el._cls.add(c) : el._cls.delete(c); },
                add(c) { el._cls.add(c); }, remove(c) { el._cls.delete(c); }, contains(c) { return el._cls.has(c); }},
    setAttribute(k, v) { el._attrs[k] = v; }, getAttribute(k) { return el._attrs[k]; },
    addEventListener(t, f) { el._ev[t] = f; }, focus() {}, remove() {}, appendChild() {},
    click() { (el.onclick || el._ev.click || (() => {}))({target: el}); }};
  return el;
}

function makeLeaflet(log) {
  const L = {};
  class Evented {
    constructor() { this._h = {}; }
    on(t, f, c) { t.split(' ').forEach(x => (this._h[x] = this._h[x] || []).push([f, c])); return this; }
    off(t, f) { t.split(' ').forEach(x => { this._h[x] = (this._h[x] || []).filter(h => h[0] !== f); }); return this; }
    fire(t, e = {}) { (this._h[t] || []).slice().forEach(([f, c]) => f.call(c || this, e)); return this; }
  }
  L.latLng = (a, b) => (Array.isArray(a) ? {lat: a[0], lng: a[1]} : (typeof a === 'object' ? a : {lat: a, lng: b}));
  L.latLngBounds = b => ({b});
  L.divIcon = o => o;
  class Layer extends Evented {
    addTo(m) { (m.addLayer ? m.addLayer(this) : null); return this; }
  }
  L.Layer = Layer;
  L.Layer.extend = proto => { class X extends Layer {} Object.assign(X.prototype, proto); return X; };
  class Poly extends Layer { constructor(ll, o) { super(); this.ll = ll; this.o = o; } }
  L.polyline = (ll, o) => { log.polylines++; return new Poly(ll, o); };
  L.polygon = (ll, o) => { log.polygons++; return new Poly(ll, o); };
  class Marker extends Layer {
    constructor(ll, o) { super(); this.ll = L.latLng(ll); this.o = o; }
    setLatLng(ll) { this.ll = L.latLng(ll); return this; } getLatLng() { return this.ll; }
  }
  L.marker = (ll, o) => { log.markers++; return new Marker(ll, o); };
  L.tileLayer = () => new Layer();
  L.layerGroup = () => { const g = new Layer(); g.layers = []; g.addLayer = x => g.layers.push(x); g.clearLayers = () => { g.layers = []; }; return g; };
  L.DomUtil = {
    create: () => {
      const ctx = {setTransform() {}, beginPath() { log.paths++; }, moveTo() { log.moveTo++; }, lineTo() {}, stroke() { log.strokes++; }};
      return {style: {}, getContext: () => ctx, remove() {}, width: 0, height: 0};
    },
    setPosition() {},
  };
  L.map = () => {
    const m = new Evented();
    Object.assign(m, {
      zoom: 14, layers: new Set(),
      setView(c, z) { m.zoom = z || m.zoom; return m; },
      zoomControl: {setPosition() {}}, attributionControl: {setPosition() {}, setPrefix() {}},
      createPane: () => ({style: {}}), getPane: () => ({appendChild() {}}),
      fitBounds(b, o) { log.fitBounds = b; log.fitCount = (log.fitCount || 0) + 1; log.fitOpts = o; m.zoom = 14; return m; }, setMaxBounds() {},
      getZoom: () => m.zoom, getSize: () => ({x: 390, y: 844}),
      containerPointToLayerPoint: () => ({x: 0, y: 0}),
      getPixelOrigin: () => {   // pixel origin for a 390x844 view centred on BU at the current zoom
        const sc = 256 * 2 ** m.zoom, lat = 42.3505 * Math.PI / 180;
        return {x: (-71.105 / 360 + 0.5) * sc - 195, y: (0.5 - Math.log(Math.tan(Math.PI / 4 + lat / 2)) / (2 * Math.PI)) * sc - 422};
      },
      addLayer(l) { m.layers.add(l); l._map = m; if (l.onAdd) l.onAdd(m); return m; },
      removeLayer(l) { m.layers.delete(l); if (l.onRemove) l.onRemove(m); return m; },
    });
    return m;
  };
  return L;
}

// ------------------------------------------------------------------ one page "visit"
const IDS = ['map', 'msg', 'result', 'resLabel', 'resSun', 'resDist', 'shSun', 'shDist', 'resNote', 'locate', 'pickStart',
  'date', 'time', 'now', 'sunInfo', 'showSun', 'clear', 'handle', 'sheet', 'aboutBtn', 'about', 'aboutClose'];

async function visit({sw, nowISO, geo}) {
  const els = Object.fromEntries(IDS.map(i => [i, makeEl(i)]));
  els.showSun.checked = true; els.result.hidden = true; els.about.hidden = true;
  const segBtns = ['short', 'some', 'max'].map(o => { const b = makeEl('opt-' + o); b.dataset.opt = o; return b; });
  const log = {polylines: 0, polygons: 0, markers: 0, paths: 0, moveTo: 0, strokes: 0};
  const store = {};
  const g = {
    console, URL, Response, Blob, DecompressionStream, Intl, Math, JSON, Promise, setTimeout, clearTimeout,
    Float32Array, Float64Array, Int32Array, Uint8Array, Uint16Array, Uint32Array, Map, Set, Array, Object, Number, String,
    Error, TypeError, performance, Infinity, NaN, isFinite, parseInt, parseFloat,
    document: {getElementById: id => els[id], querySelectorAll: () => segBtns, addEventListener() {}},
    localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }},
    location: {protocol: 'https:', href: BASE},
    navigator: {geolocation: {getCurrentPosition: (ok, err) => (geo ? ok({coords: {latitude: geo[0], longitude: geo[1]}}) : err({message: 'denied'}))}},
    devicePixelRatio: 3, innerWidth: 390, innerHeight: 844,
  };
  g.window = g; g.self = g;
  g.addEventListener = () => {};
  g.fetch = (u, o) => sw.fetch(u);
  // freeze "now"
  const RealDate = Date, fixed = new RealDate(nowISO).getTime();
  g.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [fixed])); } static now() { return fixed; } };
  g.Date.UTC = RealDate.UTC;
  vm.createContext(g);
  g.L = makeLeaflet(log);
  vm.runInContext(fs.readFileSync(path.join(SITE, 'js', 'core.js'), 'utf8'), g, {filename: 'core.js'});
  vm.runInContext(fs.readFileSync(path.join(SITE, 'js', 'app.js'), 'utf8'), g, {filename: 'app.js'});
  const S = g.__sunwalk;
  const t = performance.now();
  for (let i = 0; i < 400 && !(S.net && /Tap the map|outside|Couldn/.test(els.msg.innerHTML)); i++) await new Promise(r => setTimeout(r, 25));
  return {g, S, els, segBtns, log, loadMs: performance.now() - t};
}

async function waitFor(fn, ms = 10000) {
  const t = Date.now();
  while (!fn()) { if (Date.now() - t > ms) return false; await new Promise(r => setTimeout(r, 20)); }
  return true;
}

(async () => {
  const caches = makeCaches();
  const sw = startServiceWorker(caches);
  await sw.install();
  check('service worker precaches the app shell', (await (await caches.open('sunwalk-shell-v1')).keys()).length >= 10);

  // ---- visit 1: online, 2 Dec 2026 15:00 local (sun still up -> default = now)
  let v = await visit({sw, nowISO: '2026-12-02T20:00:00Z', geo: [42.3505, -71.1050]});
  report.timings.first_load_ms = Math.round(v.loadMs);
  const {S, els} = v;
  check('page loads network + manifest', S.net && S.net.nSeg > 90000, els.msg.innerHTML);
  check('default departure = now when the sun is up', els.date.value === '2026-12-02' && els.time.value === '15:00',
        `${els.date.value} ${els.time.value}`);
  check('outline drawn and view fitted', v.log.polygons === 1 && v.log.fitBounds);
  check('walkway sun canvas drawn', v.log.strokes > 0 && v.log.moveTo > 100, JSON.stringify(v.log));
  check('sun info shows sunset', /Sunset 16:1\d/.test(els.sunInfo.textContent), els.sunInfo.textContent);

  // locate (inside the area) -> start
  els.locate.click();
  check('"Use my location" sets the start inside the area', S.start && Math.abs(S.start.lat - 42.3505) < 1e-9, els.msg.innerHTML);
  // tap the destination: Coolidge Corner
  const mp = S.map;
  check('test can reach the map object', !!mp);
  let t = performance.now();
  mp.fire('click', {latlng: {lat: 42.3420, lng: -71.1215}});
  await waitFor(() => S.result);
  report.timings.plan_ms_wall = Math.round(performance.now() - t);
  report.timings.route_ms = Math.round(S.result ? S.result.ms : -1);
  check('tap destination -> route planned', S.result && !els.result.hidden, els.msg.innerHTML);
  check('phone: sheet collapses and the map fits the route above it', els.sheet._cls.has('collapsed') && v.log.fitCount >= 2 &&
        v.log.fitOpts && v.log.fitOpts.paddingBottomRight, JSON.stringify(v.log.fitOpts));
  check('stats filled (chosen vs shortest)', /%/.test(els.resSun.textContent) && /%/.test(els.shSun.textContent) && /km|m/.test(els.resDist.textContent),
        `${els.resSun.textContent} / ${els.shSun.textContent}: ${els.resNote.innerHTML}`);
  report.dec_bu_to_coolidge = {max_sun: els.resSun.textContent, shortest: els.shSun.textContent, dist: els.resDist.textContent, note: els.resNote.innerHTML};

  // options
  const results = {};
  for (const b of v.segBtns) {
    S.result = null; b.click(); await waitFor(() => S.result);
    results[b.dataset.opt] = {dist: Math.round(S.result.route.dist), sun: Math.round(100 * S.result.route.sunPct),
      same: S.result.sameAsShortest, note: els.resNote.innerHTML.replace(/<[^>]+>/g, '')};
  }
  report.options_dec = results;
  check('Shortest option = shortest route', results.short.same && results.short.dist === Math.round(S.result.shortest.dist));
  check('Max sun at least as sunny as Some sun', results.max.sun >= results.some.sun - 1, JSON.stringify(results));
  check('option remembered', v.g.localStorage.getItem('sunwalk.option') === 'max');

  // switch day: 20 Mar 2027 17:30, then 21 Jun 2027 18:30
  for (const [d, tm] of [['2027-03-20', '17:30'], ['2027-06-21', '18:30']]) {
    els.date.value = d; els.time.value = tm; S.result = null;
    await els.date.onchange();
    await waitFor(() => S.result);
    check(`switch day to ${d}: plans with that day's sun map`, S.result && S.dayKey === d, els.msg.innerHTML);
    report['route_' + d] = {sun: els.resSun.textContent, shortest: els.shSun.textContent, dist: els.resDist.textContent,
                            note: els.resNote.innerHTML.replace(/<[^>]+>/g, '')};
  }

  // near sunset in December there is nothing to trade: the page must say so
  els.date.value = '2026-12-02'; els.time.value = '16:02'; S.result = null;
  await els.date.onchange();
  await waitFor(() => S.result);
  check('"No sunnier route within 1.6x distance" shown when the sunny route = shortest',
        S.result && S.result.sameAsShortest && /No sunnier route within 1\.6× distance/.test(els.resNote.innerHTML), els.resNote.innerHTML);

  // ---- offline: reload the app with the network off
  net.offline = true;
  let v2 = await visit({sw, nowISO: '2027-06-21T22:00:00Z', geo: [42.3505, -71.1050]});
  check('offline reload: app opens from the cache', v2.S.net && v2.S.net.nSeg > 90000, v2.els.msg.innerHTML);
  check('offline reload: today (21 Jun, cached) is the default day', v2.els.date.value === '2027-06-21', v2.els.date.value);
  const mp2 = v2.S.map;
  mp2.fire('click', {latlng: {lat: 42.3505, lng: -71.1050}});
  mp2.fire('click', {latlng: {lat: 42.3420, lng: -71.1215}});
  await waitFor(() => v2.S.result);
  check('offline: plan on the cached day works', v2.S.result && !v2.els.result.hidden, v2.els.msg.innerHTML);
  v2.els.date.value = '2027-09-01'; v2.els.time.value = '15:00';
  await v2.els.date.onchange();
  await waitFor(() => /err|Failed|fetch|offline/i.test(v2.els.msg.innerHTML) || v2.els.msg.classList.contains('err'));
  check('offline: an uncached day fails with a message', v2.els.msg.classList.contains('err'), v2.els.msg.innerHTML);
  net.offline = false;

  // ---- after sunset: default = tomorrow, an hour before sunset; outside location rejected
  let v3 = await visit({sw, nowISO: '2026-12-02T23:30:00Z', geo: [42.3736, -71.1190]});
  check('after sunset: default is tomorrow, sunset - 60 min', v3.els.date.value === '2026-12-03' && /^15:1\d$/.test(v3.els.time.value),
        `${v3.els.date.value} ${v3.els.time.value}`);
  v3.els.locate.click();
  check('location outside the area is refused with a message', !v3.S.start && /outside/.test(v3.els.msg.innerHTML), v3.els.msg.innerHTML);

  const dataCache = await caches.open('sunwalk-data-v1');
  report.sw_data_cache = (await dataCache.keys()).map(k => k.url.replace(BASE, ''));
  report.failures = failures;
  console.log(JSON.stringify(report, null, 1));
  process.exit(failures ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
