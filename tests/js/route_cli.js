// Run the browser router (site/js/core.js) in node on a batch of queries.
// usage: node tests/js/route_cli.js queries.json  -> JSON results on stdout
// queries.json: {"queries": [{"src": node, "dst": node, "date": "YYYY-MM-DD", "t0": unixSeconds, "w": 0..1}
//                            | {"start": [lat, lon], "end": [lat, lon], ...}]}
'use strict';
const fs = require('fs');
const path = require('path');
const SW = require('../../site/js/core.js');

const DATA = path.join(__dirname, '..', '..', 'site', 'data');
const toAB = b => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);

async function main() {
  const q = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const manifest = JSON.parse(fs.readFileSync(path.join(DATA, 'manifest.json'), 'utf8'));
  let t = performance.now();
  const net = new SW.Network(await SW.gunzipMaybe(toAB(fs.readFileSync(path.join(DATA, manifest.network.file)))),
                             manifest.network);
  const loadMs = performance.now() - t;
  const router = new SW.Router(net, manifest.router);
  const days = {};
  const out = [];
  for (const x of q.queries) {
    const e = SW.dayEntry(manifest, x.date);
    if (!days[e.md]) {
      days[e.md] = new SW.SunDay(await SW.gunzipMaybe(toAB(fs.readFileSync(path.join(DATA, e.file)))), 0);
    }
    const day = days[e.md];
    day.setEpoch(SW.dayEpoch(x.date));
    t = performance.now();
    const r = x.start ? router.route(x.start, x.end, x.t0, day, x.w) : router.routeNodes(x.src, x.dst, x.t0, day, x.w);
    const ms = performance.now() - t;
    out.push({dist: r.route.dist, sun_pct: r.route.sunPct, segs: r.route.segs, short_dist: r.shortest.dist,
              short_sun_pct: r.shortest.sunPct, same: r.sameAsShortest, wk: r.effectiveWk, ms,
              nodes: r.nodes || null, snap_m: r.snapM || null});
  }
  process.stdout.write(JSON.stringify({load_ms: loadMs, results: out}));
}
main().catch(e => { console.error(e); process.exit(1); });
