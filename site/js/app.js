/* Sun Walk page: map, bottom sheet, data loading and routing in the browser (no server). */
(function () {
  'use strict';
  const SW = window.SunWalk;
  const $ = id => document.getElementById(id);

  // Route preferences -> sun weight w. Chosen from a sweep over w (out/deploy_options.txt, DECISIONS.md):
  // w = 0.2 gets ~70% of the maximum sun gain for ~2.5% extra distance on average (w = 1: ~8%); w = 1 is the full trade-off
  // (never more than 1.6x the shortest distance).
  const OPTIONS = {short: {label: 'Shortest', w: 0}, some: {label: 'Some sun', w: 0.2}, max: {label: 'Max sun', w: 1}};
  const SUN = '#f5b300', SHADE = '#6b7280';

  const S = {
    manifest: null, net: null, router: null, ver: '', tz: 'America/New_York',
    day: null, dayKey: '', days: new Map(),
    start: null, end: null, mode: 'auto', option: 'max', result: null, sunNow: null,
  };
  window.__sunwalk = S;   // for debugging / tests

  // ------------------------------------------------------------------ map
  const map = L.map('map', {zoomControl: true, attributionControl: true})
    .setView([42.3495, -71.104], 14);
  map.zoomControl.setPosition('topright');
  map.attributionControl.setPosition('topright');
  map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, crossOrigin: true,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> · LiDAR USGS 3DEP',
  }).addTo(map);
  S.map = map;
  map.createPane('sunpane').style.zIndex = 350;
  const routeLayer = L.layerGroup().addTo(map);
  let startMarker = null, endMarker = null, meMarker = null, outlineLayer = null;

  // Walkway sun map: one canvas, redrawn on move/zoom from precomputed Web-Mercator coordinates.
  const SunLayer = L.Layer.extend({
    onAdd(m) {
      this._c = L.DomUtil.create('canvas', 'sunlayer');
      this._c.style.pointerEvents = 'none';
      m.getPane('sunpane').appendChild(this._c);
      m.on('moveend zoomend resize viewreset', this.redraw, this);
      m.on('zoomstart', this._hide, this);
      this.redraw();
    },
    onRemove(m) {
      m.off('moveend zoomend resize viewreset', this.redraw, this);
      m.off('zoomstart', this._hide, this);
      this._c.remove();
    },
    _hide() { if (this._c) this._c.style.display = 'none'; },
    setData(merc, off, sun) { this._merc = merc; this._off = off; this._sun = sun; this.redraw(); },
    redraw() {
      const m = this._map, c = this._c;
      if (!m || !c) return;
      c.style.display = '';
      const size = m.getSize(), dpr = Math.min(window.devicePixelRatio || 1, 2);
      const tl = m.containerPointToLayerPoint([0, 0]);
      L.DomUtil.setPosition(c, tl);
      c.width = size.x * dpr; c.height = size.y * dpr; c.style.width = size.x + 'px'; c.style.height = size.y + 'px';
      const ctx = c.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (!this._sun || !this._merc) return;
      const z = m.getZoom(), sc = 256 * Math.pow(2, z), po = m.getPixelOrigin();
      const ox = po.x + tl.x, oy = po.y + tl.y, P = this._merc, off = this._off, sun = this._sun;
      const pad = 60, W = size.x + pad, H = size.y + pad;
      const bins = z >= 16 ? [[-1, 0.5, SHADE, 0.35, 2]] : [];
      bins.push([0.5, 0.75, SUN, 0.55, z >= 15 ? 4 : 3], [0.75, 0.9, SUN, 0.75, z >= 15 ? 4 : 3],
                [0.9, 2, SUN, 0.95, z >= 15 ? 4.5 : 3]);
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      for (const [lo, hi, col, alpha, wdt] of bins) {
        ctx.beginPath();
        for (let s = 0; s < sun.length; s++) {
          const v = sun[s];
          if (v < lo || v >= hi) continue;
          const a = off[s], b = off[s + 1];
          const x0 = P[2 * a] * sc - ox, y0 = P[2 * a + 1] * sc - oy;
          if (x0 < -pad || y0 < -pad || x0 > W || y0 > H) continue;
          ctx.moveTo(x0, y0);
          for (let p = a + 1; p < b; p++) ctx.lineTo(P[2 * p] * sc - ox, P[2 * p + 1] * sc - oy);
        }
        ctx.strokeStyle = col; ctx.globalAlpha = alpha; ctx.lineWidth = wdt;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    },
  });
  const sunLayer = new SunLayer();

  // ------------------------------------------------------------------ helpers
  function msg(html, err) { $('msg').innerHTML = html; $('msg').classList.toggle('err', !!err); }
  const fmtDist = m => m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
  const fmtMin = s => `${Math.max(1, Math.round(s / 60))} min`;
  const pct = x => `${Math.round(100 * x)}%`;
  const hm = t => SW.epochToLocal(t, S.tz).time;

  async function fetchBin(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return SW.gunzipMaybe(await r.arrayBuffer());
  }

  function inside(lat, lon) {   // point in the study-area outline (Boston + Brookline inside the box)
    let hit = false;
    for (const ring of S.manifest.outline) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [yi, xi] = ring[i], [yj, xj] = ring[j];
        if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) hit = !hit;
      }
    }
    return hit;
  }

  // ------------------------------------------------------------------ data
  async function loadDay(date) {
    const e = SW.dayEntry(S.manifest, date);
    let day = S.days.get(e.md);
    if (!day) {
      msg(`Loading the sun map for ${date}…`);
      day = new SW.SunDay(await fetchBin(`data/${e.file}?v=${S.ver}`), SW.dayEpoch(date));
      S.days.set(e.md, day);
      while (S.days.size > 3) S.days.delete(S.days.keys().next().value);
    }
    day.setEpoch(SW.dayEpoch(date));
    S.day = day; S.dayKey = date;
    return day;
  }

  function departure() {
    const date = $('date').value, time = $('time').value;
    let t0 = SW.localToEpoch(date, time, S.tz), note = '';
    if (t0 < S.day.start) { note = `Sun maps start at ${hm(S.day.start)}; planning from then.`; t0 = S.day.start; }
    else if (t0 >= S.day.sunset) note = `The sun has set by ${time} (sunset ${hm(S.day.sunset)}): every route is in shade.`;
    return {t0, note};
  }

  function defaultWhen() {
    const now = Math.floor(Date.now() / 60000) * 60, today = SW.epochToLocal(now, S.tz).date;
    const e = SW.dayEntry(S.manifest, today), ss = SW.dayEpoch(today) + e.sunset_s;
    if (now < ss - 10 * 60) return {date: today, time: SW.epochToLocal(Math.max(now, SW.dayEpoch(today) + e.first_s), S.tz).time};
    const tomorrow = SW.epochToLocal(SW.dayEpoch(today) + 86400 + 15 * 3600, S.tz).date;
    const e2 = SW.dayEntry(S.manifest, tomorrow);
    return {date: tomorrow, time: SW.epochToLocal(SW.dayEpoch(tomorrow) + e2.sunset_s - 3600, S.tz).time};
  }

  function updateSunInfo() {
    const d = S.day, {t0} = departure(), p = d.position(t0);
    const month = +$('date').value.slice(5, 7), tr = S.manifest.canopy_transmittance[String(month)];
    $('sunInfo').textContent = `Sunset ${hm(d.sunset)} · sun maps ${hm(d.start)}–sunset · ` +
      (p.alt > 0.5 ? `sun ${Math.round(p.alt)}° high at ${hm(t0)}` : 'sun down') +
      ` · trees ${tr >= 0.5 ? 'bare' : 'in leaf'}`;
  }

  function refreshSunLayer() {
    if (!S.net || !S.day) return;
    S.sunNow = S.day.all(departure().t0);
    if ($('showSun').checked) sunLayer.setData(S.merc, S.net.geomOff, S.sunNow);
  }

  // ------------------------------------------------------------------ points
  function pin(cls, label) {
    return L.divIcon({className: '', iconSize: [30, 30], iconAnchor: [15, 15], html: `<div class="pin ${cls}">${label}</div>`});
  }
  function setStart(ll, why) {
    if (!inside(ll.lat, ll.lng)) { msg(`That ${why || 'point'} is outside the Sun Walk area (Back Bay, Fenway, BU, Allston, North Brookline).`, true); return false; }
    if (startMarker) startMarker.setLatLng(ll);
    else {
      startMarker = L.marker(ll, {icon: pin('a', 'A'), draggable: true, keyboard: false}).addTo(map);
      startMarker.on('dragend', () => { if (inside(startMarker.getLatLng().lat, startMarker.getLatLng().lng)) plan(); });
    }
    S.start = ll;
    return true;
  }
  function setEnd(ll) {
    if (!inside(ll.lat, ll.lng)) { msg('That destination is outside the Sun Walk area.', true); return false; }
    if (endMarker) endMarker.setLatLng(ll);
    else {
      endMarker = L.marker(ll, {icon: pin('b', 'B'), draggable: true, keyboard: false}).addTo(map);
      endMarker.on('dragend', () => { S.end = endMarker.getLatLng(); plan(); });
    }
    S.end = ll;
    return true;
  }
  function prompt() {
    if (!S.start) msg('Tap the map to set your <b>start</b>, or use your location.');
    else if (!S.end) msg('Now tap your <b>destination</b>.');
  }

  map.on('click', e => {
    if (!S.net) return;
    if (S.mode === 'start' || !S.start) {
      S.mode = 'auto'; $('pickStart').classList.remove('active');
      if (setStart(e.latlng)) { if (S.end) plan(); else prompt(); }
    } else if (setEnd(e.latlng)) plan();
  });

  function locate() {
    if (!navigator.geolocation) { msg('Location isn’t available in this browser. Tap the map instead.', true); return; }
    msg('Finding your location…');
    navigator.geolocation.getCurrentPosition(pos => {
      const ll = L.latLng(pos.coords.latitude, pos.coords.longitude);
      if (!inside(ll.lat, ll.lng)) {
        msg('You’re outside the Sun Walk area (Back Bay, Fenway, BU, Allston, North Brookline). Tap the map to choose a start.', true);
        return;
      }
      if (meMarker) meMarker.setLatLng(ll);
      else meMarker = L.marker(ll, {icon: L.divIcon({className: '', iconSize: [16, 16], html: '<div class="me"></div>'}),
                                    interactive: false, keyboard: false}).addTo(map);
      setStart(ll, 'location');
      map.setView(ll, Math.max(map.getZoom(), 16));
      if (S.end) plan(); else prompt();
    }, err => msg(`Couldn’t get your location (${err.message || 'permission denied'}). Tap the map instead.`, true),
    {enableHighAccuracy: true, timeout: 15000, maximumAge: 60000});
  }

  // ------------------------------------------------------------------ routing
  function drawRoute(res) {
    routeLayer.clearLayers();
    const net = S.net, R = res.route;
    const sh = []; res.shortest.segs.forEach((s, i) => net.coords(s, res.shortest.fwd[i]).forEach(p => sh.push(p)));
    if (!res.sameAsShortest) L.polyline(sh, {color: '#2563eb', weight: 9, opacity: 0.28, lineCap: 'round', interactive: false}).addTo(routeLayer);
    const all = []; R.segs.forEach((s, i) => net.coords(s, R.fwd[i]).forEach(p => all.push(p)));
    L.polyline(all, {color: '#1f2430', weight: 9, opacity: 0.8, interactive: false}).addTo(routeLayer);
    // runs of consecutive sunny / shaded segments
    let run = [], cls = null;
    const flush = () => {
      if (run.length > 1) L.polyline(run, {color: cls ? SUN : SHADE, weight: 5, opacity: 1, interactive: false}).addTo(routeLayer);
    };
    R.segs.forEach((s, i) => {
      const c = net.coords(s, R.fwd[i]), sunny = R.sun[i] >= 0.5;
      if (sunny !== cls) { flush(); run = run.length ? [run[run.length - 1]] : []; cls = sunny; }
      c.forEach(p => run.push(p));
    });
    flush();
    // collapse the sheet on phones so the route stays visible, and fit the route into the uncovered part of the map
    const phone = window.innerWidth < 900;
    if (phone && !S.fitted) $('sheet').classList.add('collapsed');
    S.fitted = true;
    const sheet = $('sheet'), sheetH = sheet.offsetHeight || 300, sheetW = sheet.offsetWidth || 400;
    map.fitBounds(L.latLngBounds(all), phone
      ? {paddingTopLeft: [30, 80], paddingBottomRight: [30, sheetH + 20], maxZoom: 17}
      : {paddingTopLeft: [sheetW + 40, 40], paddingBottomRight: [40, 40], maxZoom: 17});
  }

  function showResult(res, t0, note) {
    const R = res.route, Sh = res.shortest, opt = OPTIONS[S.option];
    $('resLabel').textContent = opt.label;
    $('resSun').textContent = pct(R.sunPct);
    $('resDist').textContent = `${fmtDist(R.dist)} · ${fmtMin(R.timeS)} · arrive ${hm(t0 + R.timeS)}`;
    $('shSun').textContent = pct(Sh.sunPct);
    $('shDist').textContent = `${fmtDist(Sh.dist)} · ${fmtMin(Sh.timeS)}`;
    let n;
    if (S.option === 'short') n = 'Shortest route. Pick <b>Some sun</b> or <b>Max sun</b> to trade distance for sunshine.';
    else if (res.sameAsShortest) {
      n = `<b>No sunnier route within ${res.maxDetour.toFixed(1)}× distance at this time.</b>` +
          (R.sunPct < 0.05 ? ' Almost every walkway here is in shade now.' : '');
    } else {
      const extra = R.dist - Sh.dist, pts = Math.round(100 * (R.sunPct - Sh.sunPct));
      const cost = extra < 10 ? `About the same distance` : `+${fmtDist(extra)} (+${Math.round(100 * extra / Sh.dist)}%)`;
      n = `${cost} for ${pts >= 1 ? `+${pts} point${pts === 1 ? '' : 's'}` : 'a little more'} of sun ` +
          `(${fmtDist(R.sunM)} vs ${fmtDist(Sh.sunM)} in sun).`;
    }
    if (res.snapM[0] > 60 || res.snapM[1] > 60) n += ` <span class="small">Snapped ${Math.round(Math.max(...res.snapM))} m to the nearest walkway.</span>`;
    if (note) n = `${note} ` + n;
    $('resNote').innerHTML = n;
    $('result').hidden = false;
  }

  async function plan() {
    if (!S.start || !S.end || !S.net) { prompt(); return; }
    try {
      await loadDay($('date').value);
      const {t0, note} = departure();
      const t = performance.now();
      const res = S.router.route([S.start.lat, S.start.lng], [S.end.lat, S.end.lng], t0, S.day, OPTIONS[S.option].w);
      res.ms = performance.now() - t;
      S.result = res;
      drawRoute(res);
      showResult(res, t0, note);
      msg(`Route planned in ${Math.round(res.ms)} ms. Tap the map to move the destination.`);
      updateSunInfo();
    } catch (e) { msg(e.message, true); console.error(e); }
  }

  async function onWhenChange() {
    if (!$('date').value || !$('time').value) return;
    try {
      await loadDay($('date').value);
      updateSunInfo();
      refreshSunLayer();
      if (S.start && S.end) await plan(); else prompt();
    } catch (e) { msg(e.message, true); }
  }

  // ------------------------------------------------------------------ UI wiring
  document.querySelectorAll('.seg button').forEach(b => b.addEventListener('click', () => {
    S.option = b.dataset.opt;
    document.querySelectorAll('.seg button').forEach(x => x.setAttribute('aria-checked', String(x === b)));
    try { localStorage.setItem('sunwalk.option', S.option); } catch (e) {}
    if (S.start && S.end) plan();
  }));
  $('locate').onclick = locate;
  $('pickStart').onclick = () => {
    S.mode = S.mode === 'start' ? 'auto' : 'start';
    $('pickStart').classList.toggle('active', S.mode === 'start');
    if (S.mode === 'start') msg('Tap the map to set the <b>start</b>.'); else prompt();
  };
  $('date').onchange = onWhenChange;
  $('time').onchange = onWhenChange;
  $('now').onclick = () => { const w = defaultWhen(); $('date').value = w.date; $('time').value = w.time; onWhenChange(); };
  $('clear').onclick = () => {
    routeLayer.clearLayers();
    [startMarker, endMarker].forEach(m => m && map.removeLayer(m));
    startMarker = endMarker = null; S.start = S.end = null; S.result = null; S.fitted = false; $('result').hidden = true;
    $('sheet').classList.remove('collapsed'); prompt();
  };
  $('showSun').onchange = () => {
    if ($('showSun').checked) { sunLayer.addTo(map); refreshSunLayer(); } else map.removeLayer(sunLayer);
  };
  $('handle').onclick = () => $('sheet').classList.toggle('collapsed');
  $('aboutBtn').onclick = () => { $('about').hidden = false; $('aboutClose').focus(); };
  $('aboutClose').onclick = () => { $('about').hidden = true; };
  $('about').addEventListener('click', e => { if (e.target === $('about')) $('about').hidden = true; });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('about').hidden = true; });

  // ------------------------------------------------------------------ start
  async function init() {
    try { const o = localStorage.getItem('sunwalk.option'); if (OPTIONS[o]) S.option = o; } catch (e) {}
    document.querySelectorAll('.seg button').forEach(x => x.setAttribute('aria-checked', String(x.dataset.opt === S.option)));
    const r = await fetch('data/manifest.json', {cache: 'no-cache'});
    if (!r.ok) throw new Error(`data/manifest.json: HTTP ${r.status}`);
    S.manifest = await r.json();
    S.tz = S.manifest.tz;
    S.ver = S.manifest.data_version || S.manifest.generated;
    const b = S.manifest.bbox;
    outlineLayer = L.polygon(S.manifest.outline, {color: '#555', weight: 1.5, fill: false, dashArray: '5 6', interactive: false}).addTo(map);
    map.fitBounds([[b.south, b.west], [b.north, b.east]], {padding: [10, 10]});
    map.setMaxBounds(L.latLngBounds([[b.south - 0.05, b.west - 0.07], [b.north + 0.05, b.east + 0.07]]));
    const w = defaultWhen();
    $('date').value = w.date; $('time').value = w.time;
    const [netBuf] = await Promise.all([fetchBin(`data/${S.manifest.network.file}?v=${S.ver}`), loadDay(w.date)]);
    S.net = new SW.Network(netBuf, S.manifest.network);
    S.router = new SW.Router(S.net, S.manifest.router);
    // Web-Mercator coordinates (0..1 at zoom 0) of every geometry point, for the walkway canvas
    const g = S.net.geom, merc = new Float64Array(g.length);
    for (let i = 0; i < g.length; i += 2) {
      merc[i] = g[i + 1] / 360 + 0.5;
      const la = g[i] * Math.PI / 180;
      merc[i + 1] = 0.5 - Math.log(Math.tan(Math.PI / 4 + la / 2)) / (2 * Math.PI);
    }
    S.merc = merc;
    sunLayer.addTo(map);
    updateSunInfo();
    refreshSunLayer();
    prompt();
  }
  init().catch(e => { msg(`Couldn’t load Sun Walk: ${e.message}`, true); console.error(e); });

  if ('serviceWorker' in navigator && location.protocol !== 'file:') {
    window.addEventListener('load', () => navigator.serviceWorker.register('sw.js').catch(e => console.warn('service worker', e)));
  }
})();
