// Benchmark the browser router in node: random walks by straight-line distance band, w = 0.2 and 1.
// usage: node tests/js/bench.js [md]   -> table on stdout
'use strict';
const fs = require('fs'), path = require('path');
const SW = require('../../site/js/core.js');
const DATA = path.join(__dirname, '..', '..', 'site', 'data');
const toAB = b => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);

(async () => {
  const m = JSON.parse(fs.readFileSync(path.join(DATA, 'manifest.json')));
  let t = performance.now();
  const netBuf = await SW.gunzipMaybe(toAB(fs.readFileSync(path.join(DATA, m.network.file))));
  const tGz = performance.now() - t; t = performance.now();
  const net = new SW.Network(netBuf, m.network);
  const tNet = performance.now() - t;
  const router = new SW.Router(net, m.router);
  const md = process.argv[2] || '03-20';
  const e = m.sun.days.find(d => d.md === md);
  t = performance.now();
  const dayBuf = await SW.gunzipMaybe(toAB(fs.readFileSync(path.join(DATA, e.file))));
  const day = new SW.SunDay(dayBuf, SW.dayEpoch('2027-' + md));
  const tDay = performance.now() - t;
  t = performance.now(); day.all(day.sunset - 3600); const tAll = performance.now() - t;
  console.log(`load: network gunzip ${tGz.toFixed(0)} ms + decode/CSR/snap index ${tNet.toFixed(0)} ms; ` +
              `day ${md} gunzip+decode ${tDay.toFixed(0)} ms; sun of all segments at one time ${tAll.toFixed(1)} ms`);
  let seed = 12345; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  const bands = [[500, 1500], [1500, 3000], [3000, 4500], [4500, 7000]];
  const indoor = m.network.kind_indoor;
  const ok = new Uint8Array(net.nNodes);
  for (let s = 0; s < net.nSeg; s++) if (net.kind[s] !== indoor) { ok[net.u[s]] = 1; ok[net.v[s]] = 1; }
  for (let rep = 0; rep < 2; rep++) {  // first pass warms the JIT
    const rows = [];
    for (const [lo, hi] of bands) for (const w of [0.2, 1]) {
      const ms = [], dist = [];
      while (ms.length < 15) {
        const a = Math.floor(rnd() * net.nNodes), b = Math.floor(rnd() * net.nNodes);
        if (!ok[a] || !ok[b]) continue;
        const d = Math.hypot(net.nodeX[a] - net.nodeX[b], net.nodeY[a] - net.nodeY[b]);
        if (d < lo || d > hi) continue;
        const t0 = day.start + rnd() * (day.sunset - day.start - 1800);
        const s = performance.now();
        const r = router.routeNodes(a, b, t0, day, w);
        ms.push(performance.now() - s); dist.push(r.shortest.dist);
      }
      ms.sort((x, y) => x - y);
      rows.push(`${lo / 1000}-${hi / 1000} km straight (median walk ${(dist.sort((x, y) => x - y)[7] / 1000).toFixed(1)} km), w=${w}: ` +
                `median ${ms[7].toFixed(1)} ms, p90 ${ms[13].toFixed(1)} ms, max ${ms[14].toFixed(1)} ms`);
    }
    if (rep === 1) console.log(rows.join('\n'));
  }
})();
