/* Sun Walk core: data decoding, time helpers, snapping and the time-aware sunny router.
 *
 * A port of sunwalk/router.py (Router.route_nodes / _dijkstra_nb / _evaluate). Same cost formula
 *   cost(segment) = length * (1 + w*K * (1 - sun(t_mid)))
 * same K and 1.6x detour guard (ellipse pruning + halving the weight), same binary-heap Dijkstra with
 * (cost, node) ordering, so results match the Python router (tests/test_site_router.py checks this).
 *
 * Runs in browsers (window.SunWalk) and in node >= 18 (require('./core.js')).
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.SunWalk = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  // ------------------------------------------------------------------ decoding
  async function gunzipMaybe(buf) {
    const u8 = new Uint8Array(buf);
    if (u8.length < 2 || u8[0] !== 0x1f || u8[1] !== 0x8b) return buf;   // already decoded by a server/CDN
    const stream = new Blob([u8]).stream().pipeThrough(new DecompressionStream('gzip'));
    return await new Response(stream).arrayBuffer();
  }

  const TYPED = {float32: Float32Array, float64: Float64Array, int32: Int32Array, uint8: Uint8Array,
                 uint16: Uint16Array, uint32: Uint32Array};

  class Network {
    /** buf: decompressed network.bin; info: manifest.network */
    constructor(buf, info) {
      const A = {};
      for (const [k, t] of Object.entries(info.arrays)) A[k] = new TYPED[t.dtype](buf, t.offset, t.length);
      this.info = info;
      this.nSeg = info.n_seg;
      this.nNodes = info.n_nodes;
      this.u = A.u; this.v = A.v; this.kind = A.kind; this.nameIdx = A.name; this.names = info.names;
      this.len = Float64Array.from(A.len);
      this.nodeX = Float64Array.from(A.node_x);
      this.nodeY = Float64Array.from(A.node_y);
      this.geomOff = A.geom_off;
      // geometry: delta-coded integer micro-degrees -> interleaved [lat, lon, lat, lon, ...]
      const d = A.geom_dll, n = d.length / 2, g = new Float64Array(2 * n), sc = info.geom_scale;
      let la = info.geom_first[0], lo = info.geom_first[1];
      for (let i = 0; i < n; i++) { la += d[2 * i]; lo += d[2 * i + 1]; g[2 * i] = la / sc; g[2 * i + 1] = lo / sc; }
      this.geom = g;
      this._buildCSR();
      this._buildSnapIndex();
    }

    // CSR adjacency in the same order as Router.__init__ (stable argsort of concat(u, v)): for every node,
    // first the segments where it is u (by segment id), then those where it is v.
    _buildCSR() {
      const n = this.nNodes, S = this.nSeg, u = this.u, v = this.v;
      const ptr = new Int32Array(n + 1);
      for (let s = 0; s < S; s++) { ptr[u[s] + 1]++; ptr[v[s] + 1]++; }
      for (let i = 0; i < n; i++) ptr[i + 1] += ptr[i];
      const pos = ptr.slice(0, n), to = new Int32Array(2 * S), sg = new Int32Array(2 * S);
      for (let s = 0; s < S; s++) { const j = pos[u[s]]++; to[j] = v[s]; sg[j] = s; }
      for (let s = 0; s < S; s++) { const j = pos[v[s]]++; to[j] = u[s]; sg[j] = s; }
      this.ptr = ptr; this.to = to; this.sg = sg;
    }

    // Clicks snap to the nearest node of an outdoor segment (as Router.snap).
    _buildSnapIndex() {
      const n = this.nNodes, ok = new Uint8Array(n), indoor = this.info.kind_indoor;
      for (let s = 0; s < this.nSeg; s++) if (this.kind[s] !== indoor) { ok[this.u[s]] = 1; ok[this.v[s]] = 1; }
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let i = 0; i < n; i++) if (ok[i]) {
        x0 = Math.min(x0, this.nodeX[i]); y0 = Math.min(y0, this.nodeY[i]);
        x1 = Math.max(x1, this.nodeX[i]); y1 = Math.max(y1, this.nodeY[i]);
      }
      const cs = 50, nx = Math.ceil((x1 - x0) / cs) + 1, ny = Math.ceil((y1 - y0) / cs) + 1;
      const cnt = new Int32Array(nx * ny + 1);
      const cell = i => Math.floor((this.nodeY[i] - y0) / cs) * nx + Math.floor((this.nodeX[i] - x0) / cs);
      for (let i = 0; i < n; i++) if (ok[i]) cnt[cell(i) + 1]++;
      for (let c = 0; c < nx * ny; c++) cnt[c + 1] += cnt[c];
      const fill = cnt.slice(0, nx * ny), ids = new Int32Array(cnt[nx * ny]);
      for (let i = 0; i < n; i++) if (ok[i]) ids[fill[cell(i)]++] = i;
      this._snap = {x0, y0, cs, nx, ny, start: cnt, ids};
    }

    /** (lat, lon) -> local metres (UTM 19N minus the network origin), via the fitted polynomial. */
    project(lat, lon) {
      const p = this.info.projection, a = (lat - p.lat0) * p.scale, b = (lon - p.lon0) * p.scale;
      const t = [1, a, b, a * a, a * b, b * b, a * a * a, a * a * b, a * b * b, b * b * b];
      let x = 0, y = 0;
      for (let i = 0; i < t.length; i++) { x += p.cx[i] * t[i]; y += p.cy[i] * t[i]; }
      return [x, y];
    }

    /** Nearest outdoor node to (lat, lon): {node, dist} (dist in metres). Ties go to the lower node id. */
    snap(lat, lon) {
      const [x, y] = this.project(lat, lon), G = this._snap;
      const cx = Math.floor((x - G.x0) / G.cs), cy = Math.floor((y - G.y0) / G.cs);
      let best = -1, bd = Infinity;
      for (let r = 0; r < Math.max(G.nx, G.ny); r++) {
        if (best >= 0 && (r - 1) * G.cs > bd) break;
        for (let j = cy - r; j <= cy + r; j++) {
          if (j < 0 || j >= G.ny) continue;
          for (let i = cx - r; i <= cx + r; i++) {
            if (i < 0 || i >= G.nx || (Math.abs(i - cx) !== r && Math.abs(j - cy) !== r)) continue;
            const c = j * G.nx + i;
            for (let k = G.start[c]; k < G.start[c + 1]; k++) {
              const nd = G.ids[k], d = Math.hypot(this.nodeX[nd] - x, this.nodeY[nd] - y);
              if (d < bd || (d === bd && nd < best)) { bd = d; best = nd; }
            }
          }
        }
      }
      return {node: best, dist: bd};
    }

    /** [[lat, lon], ...] of segment s, in walking direction if forward is false (v -> u reversed). */
    coords(s, forward = true) {
      const out = [];
      for (let p = this.geomOff[s]; p < this.geomOff[s + 1]; p++) out.push([this.geom[2 * p], this.geom[2 * p + 1]]);
      return forward ? out : out.reverse();
    }

    name(s) { return this.names[this.nameIdx[s]]; }
  }

  const SUN_MAGIC = 0x314E5553;

  /** One day's sun map. buf: decompressed sun/MM-DD.bin; dayEpoch: unix seconds of 00:00 UTC of the date. */
  class SunDay {
    constructor(buf, dayEpoch) {
      const h = new Int32Array(buf, 0, 8);
      if (h[0] !== SUN_MAGIC) throw new Error('bad sun file');
      this.nSeg = h[2]; this.n = h[3]; this.firstS = h[4]; this.stepS = h[5]; this.levels = h[6]; this.sunsetS = h[7];
      this.az = new Float32Array(buf, 32, this.n);
      this.alt = new Float32Array(buf, 32 + 4 * this.n, this.n);
      this.q = new Uint8Array(buf, 32 + 8 * this.n, this.nSeg * this.n);      // segment-major
      this.lut = new Float32Array(this.levels + 1);                            // == numpy float32(q / levels)
      for (let i = 0; i <= this.levels; i++) this.lut[i] = i / this.levels;
      this.setEpoch(dayEpoch);
    }

    setEpoch(dayEpoch) {
      this.dayEpoch = dayEpoch;
      this.kt = new Float64Array(this.n);
      for (let k = 0; k < this.n; k++) this.kt[k] = dayEpoch + this.firstS + k * this.stepS;
      this.sunset = dayEpoch + this.sunsetS;
      this.start = dayEpoch + this.firstS;
    }

    /** Knot index lo and fraction f for time t (clamped), as Router._interp / _evaluate. */
    locate(t) {
      const kt = this.kt, n = this.n;
      if (t <= kt[0]) return [0, 0, 0];
      if (t >= kt[n - 1]) return [n - 1, n - 1, 0];
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (kt[mid] <= t) lo = mid; else hi = mid; }
      return [lo, hi, (t - kt[lo]) / (kt[hi] - kt[lo])];
    }

    /** Sun fraction of segment s at time t. */
    sun(s, t) {
      const [lo, hi, f] = this.locate(t), b = s * this.n;
      return this.lut[this.q[b + lo]] * (1.0 - f) + this.lut[this.q[b + hi]] * f;
    }

    /** Sun fraction of every segment at time t (Float32Array), for drawing the walkway sun map. */
    all(t) {
      const [lo, hi, f] = this.locate(t), out = new Float32Array(this.nSeg), n = this.n, L = this.lut, q = this.q;
      for (let s = 0; s < this.nSeg; s++) out[s] = L[q[s * n + lo]] * (1 - f) + L[q[s * n + hi]] * f;
      return out;
    }

    /** Sun azimuth / altitude at t (linear between knots). */
    position(t) {
      const [lo, hi, f] = this.locate(t);
      return {az: this.az[lo] * (1 - f) + this.az[hi] * f, alt: this.alt[lo] * (1 - f) + this.alt[hi] * f};
    }
  }

  // ------------------------------------------------------------------ router
  class Heap {   // binary min-heap on (cost, node), the same total order as Python's heapq of tuples
    constructor(cap = 1024) { this.c = new Float64Array(cap); this.n = new Int32Array(cap); this.size = 0; }
    clear() { this.size = 0; }
    _less(i, j) { const a = this.c[i], b = this.c[j]; return a < b || (a === b && this.n[i] < this.n[j]); }
    _swap(i, j) {
      const c = this.c[i]; this.c[i] = this.c[j]; this.c[j] = c;
      const n = this.n[i]; this.n[i] = this.n[j]; this.n[j] = n;
    }
    push(c, n) {
      if (this.size === this.c.length) {
        const c2 = new Float64Array(this.size * 2); c2.set(this.c); this.c = c2;
        const n2 = new Int32Array(this.size * 2); n2.set(this.n); this.n = n2;
      }
      let i = this.size++;
      this.c[i] = c; this.n[i] = n;
      while (i > 0) { const p = (i - 1) >> 1; if (!this._less(i, p)) break; this._swap(i, p); i = p; }
    }
    pop() {   // sets this.topC / this.topN
      this.topC = this.c[0]; this.topN = this.n[0];
      const last = --this.size;
      if (last > 0) {
        this.c[0] = this.c[last]; this.n[0] = this.n[last];
        let i = 0;
        for (;;) {
          const l = 2 * i + 1, r = l + 1;
          let m = i;
          if (l < last && this._less(l, m)) m = l;
          if (r < last && this._less(r, m)) m = r;
          if (m === i) break;
          this._swap(i, m); i = m;
        }
      }
    }
  }

  class Router {
    /** net: Network; opts: manifest.router ({K, max_detour, bound_slack, walk_speed}) */
    constructor(net, opts) {
      this.net = net;
      this.K = opts.K;
      this.maxDetour = opts.max_detour;
      this.boundSlack = opts.bound_slack;
      this.speed = opts.walk_speed;
      const n = net.nNodes;
      this.best = new Float64Array(n);
      this.dist = new Float64Array(n);
      this.prevSeg = new Int32Array(n);
      this.prevNode = new Int32Array(n);
      this.done = new Uint8Array(n);
      this.heap = new Heap(4096);
    }

    /** Dijkstra on cost; day may be null when wk == 0. Returns {cost, segs, fwd} or null. (_dijkstra_nb) */
    search(src, dst, t0, day, wk, bound) {
      const net = this.net, ptr = net.ptr, to = net.to, sg = net.sg, L = net.len, nx = net.nodeX, ny = net.nodeY;
      const best = this.best, dist = this.dist, prevSeg = this.prevSeg, prevNode = this.prevNode, done = this.done;
      best.fill(Infinity); dist.fill(0); prevSeg.fill(-1); prevNode.fill(-1); done.fill(0);
      const dx = nx[dst], dy = ny[dst], speed = this.speed;
      const heap = this.heap; heap.clear();
      // sun lookup inlined (SunDay.sun) for speed
      let kt = null, q = null, lut = null, n = 0;
      if (wk > 0) { kt = day.kt; q = day.q; lut = day.lut; n = day.n; }
      best[src] = 0.0;
      heap.push(0.0, src);
      let reached = false;
      while (heap.size > 0) {
        heap.pop();
        const c = heap.topC, a = heap.topN;
        if (done[a]) continue;
        done[a] = 1;
        if (a === dst) { reached = true; break; }
        const da = dist[a];
        for (let j = ptr[a]; j < ptr[a + 1]; j++) {
          const b = to[j];
          if (done[b]) continue;
          const s = sg[j], ln = L[s], nd = da + ln;
          if (bound > 0.0) {
            const ex = nx[b] - dx, ey = ny[b] - dy;
            if (nd + Math.sqrt(ex * ex + ey * ey) > bound) continue;
          }
          let cost;
          if (wk > 0.0) {
            const t = t0 + (da + 0.5 * ln) / speed;
            let sun;
            if (t <= kt[0]) sun = lut[q[s * n]];
            else if (t >= kt[n - 1]) sun = lut[q[s * n + n - 1]];
            else {
              let lo = 0, hi = n - 1;
              while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (kt[mid] <= t) lo = mid; else hi = mid; }
              const f = (t - kt[lo]) / (kt[hi] - kt[lo]);
              sun = lut[q[s * n + lo]] * (1.0 - f) + lut[q[s * n + hi]] * f;
            }
            cost = ln * (1.0 + wk * (1.0 - sun));
          } else cost = ln;
          const nc = c + cost;
          if (nc < best[b] - 1e-9) {
            best[b] = nc; dist[b] = nd; prevSeg[b] = s; prevNode[b] = a;
            heap.push(nc, b);
          }
        }
      }
      if (!reached) return null;
      const segs = [], fwd = [];
      let x = dst;
      while (x !== src) { const s = prevSeg[x]; segs.push(s); fwd.push(net.v[s] === x); x = prevNode[x]; }
      segs.reverse(); fwd.reverse();
      return {cost: best[dst], segs, fwd};
    }

    /** Per-segment sun at the time the walker reaches each midpoint (Router._evaluate). */
    evaluate(r, t0, day) {
      const L = this.net.len, segs = r.segs, sun = new Array(segs.length);
      let cum = 0, sunM = 0;
      for (let i = 0; i < segs.length; i++) {
        const ln = L[segs[i]], t = t0 + (cum + ln / 2) / this.speed;
        sun[i] = day ? day.sun(segs[i], t) : 0;
        cum += ln;
      }
      for (let i = 0; i < segs.length; i++) sunM += L[segs[i]] * sun[i];
      return {segs, fwd: r.fwd, cost: r.cost, dist: cum, timeS: cum / this.speed, sun,
              sunM, sunPct: cum > 0 ? sunM / cum : 0};
    }

    /** Sunny route between two node ids (Router.route_nodes). w in [0, 1]. */
    routeNodes(src, dst, t0, day, w) {
      w = Math.min(Math.max(w, 0), 1);
      const md = this.maxDetour;
      const short = this.search(src, dst, t0, null, 0.0, 0.0);
      if (!short) throw new Error('no path between these points');
      const sp = this.evaluate(short, t0, day);
      const bound = md < 10 ? md * sp.dist + this.boundSlack : 0.0;
      let wk = w * this.K, best = null, tries = 0;
      for (;;) {
        const r = wk > 0 ? this.search(src, dst, t0, day, wk, bound) : short;
        if (r) {
          const p = this.evaluate(r, t0, day);
          tries++;
          if (p.dist <= md * sp.dist + 1e-6 || wk <= md - 1 || tries > 8) { best = p; break; }
        } else if (wk <= md - 1) { best = sp; break; }
        wk = Math.max(wk / 2, md - 1);
      }
      const same = best.segs.length === sp.segs.length && best.segs.every((s, i) => s === sp.segs[i]);
      return {route: best, shortest: sp, effectiveWk: wk, sameAsShortest: same, sunWeight: w, K: this.K,
              maxDetour: md};
    }

    /** Sunny route between two [lat, lon] points (snapped to the network). */
    route(start, end, t0, day, w) {
      const a = this.net.snap(start[0], start[1]), b = this.net.snap(end[0], end[1]);
      const res = this.routeNodes(a.node, b.node, t0, day, w);
      res.snapM = [a.dist, b.dist];
      res.nodes = [a.node, b.node];
      return res;
    }
  }

  // ------------------------------------------------------------------ time helpers (America/New_York)
  const _fmt = {};
  function tzParts(epochS, tz) {
    const f = _fmt[tz] || (_fmt[tz] = new Intl.DateTimeFormat('en-US', {timeZone: tz, hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'}));
    const p = {};
    for (const x of f.formatToParts(new Date(epochS * 1000))) p[x.type] = x.value;
    return {y: +p.year, mo: +p.month, d: +p.day, h: +p.hour % 24, mi: +p.minute, s: +p.second};
  }
  /** Unix seconds for local wall time 'YYYY-MM-DD' 'HH:MM' in tz. */
  function localToEpoch(date, hhmm, tz) {
    const [y, mo, d] = date.split('-').map(Number), [h, mi] = hhmm.split(':').map(Number);
    const want = Date.UTC(y, mo - 1, d, h, mi) / 1000;
    let t = want;
    for (let i = 0; i < 3; i++) {   // fixed-point on the zone offset (handles DST)
      const p = tzParts(t, tz), got = Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) / 1000;
      t += want - got;
    }
    return t;
  }
  function epochToLocal(epochS, tz) {
    const p = tzParts(epochS, tz), z = v => String(v).padStart(2, '0');
    return {date: `${p.y}-${z(p.mo)}-${z(p.d)}`, time: `${z(p.h)}:${z(p.mi)}`};
  }
  /** Unix seconds of 00:00 UTC of the calendar date 'YYYY-MM-DD'. */
  function dayEpoch(date) { const [y, mo, d] = date.split('-').map(Number); return Date.UTC(y, mo - 1, d) / 1000; }
  /** Manifest sun-day entry for a calendar date (any year; Feb 29 -> Feb 28; nearest day if missing). */
  function dayEntry(manifest, date) {
    const md = date.slice(5) === '02-29' ? '02-28' : date.slice(5);
    const days = manifest.sun.days;
    const hit = days.find(d => d.md === md);
    if (hit) return hit;
    const doy = s => (Date.UTC(2027, +s.slice(0, 2) - 1, +s.slice(3, 5)) - Date.UTC(2027, 0, 1)) / 864e5;
    const want = doy(md);
    let best = days[0], bd = Infinity;
    for (const d of days) {
      const x = Math.abs(doy(d.md) - want), dd = Math.min(x, 365 - x);
      if (dd < bd) { bd = dd; best = d; }
    }
    return best;
  }

  return {gunzipMaybe, Network, SunDay, Router, Heap, localToEpoch, epochToLocal, dayEpoch, dayEntry, tzParts};
});
