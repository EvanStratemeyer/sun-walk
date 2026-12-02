# Sun Walk — publish as a free, installable web app (GitHub Pages)

Work unattended. Don't stop to ask questions: make the most reasonable choice, log it in DECISIONS.md, and keep going. Commit after each step and keep PROGRESS.md updated. Read SUMMARY.md (including the Expansion section), DECISIONS.md and PERFORMANCE.md first.

Goal: a static site in `site/` that anyone can open from a link, install to their phone's home screen, and that updates automatically whenever the repo is pushed. No server at runtime: the phone downloads the walk network and the sun map for the chosen day, and routes in the browser. Keep the existing FastAPI app working for local development.

## Step 1 — Buildings newer than the LiDAR
The 2021 LiDAR misses newer buildings, for example BU's Center for Computing & Data Sciences on Comm Ave. Using the OSM buildings already fetched, find footprints where the OSM height (`height`, or `building:levels` × 3.2 m) exceeds the LiDAR DSM inside the footprint by more than about 8 m over most of its area, and burn those heights into a patched DSM. Log every patched building (name or OSM id, OSM height, LiDAR height) in DECISIONS.md, and render a before/after shade image around the CDS building. Use the patched DSM for everything below.

## Step 2 — Precompute a full year of sun maps
- Every day of the year for the expanded area. Window: from at least 3 hours before sunset up to sunset; go longer (for example from noon) if the size budget allows.
- Size budget: whole published site under 600 MB, and one day's file under about 1.5 MB, so a phone loads it quickly. Pick the time step (5 or 10 min), quantisation and compression to fit, and log the trade-offs. If needed, compute every second day and use the nearest day.
- Use a compact binary format the browser can read directly (for example a typed array, gzip/brotli-friendly). Include a small manifest JSON listing dates, times and the format.

## Step 3 — Browser router
- Export the walk network (segments, node coordinates, lengths, kinds, names, geometry for drawing) as compact binary files.
- Port the router to JavaScript: the same time-aware Dijkstra, cost formula, K and 1.6× detour guard, with a binary heap and typed arrays.
- Consistency test: for at least 40 random pairs across dates and times, the JS router (run in node) must match the Python router's route length within 1% (near-ties allowed and logged). Add this as an automated test.
- Target: under 150 ms per route on a mid-range phone (estimate from node timings and note it).

## Step 4 — Phone-first page and installable app
- Mobile layout: full-screen map with a bottom sheet for controls, large tap targets, works one-handed on an iPhone-size screen. Still fine on desktop.
- Start point: "Use my location" (browser geolocation, only if inside the area; otherwise say it's outside), or tap the map. Destination: tap the map.
- Time: default to now if the sun is still up, otherwise tomorrow an hour before sunset. Date and time pickers stay available.
- Replace the slider with three options: Shortest / Some sun / Max sun, mapped to slider values you choose from the tuning data. Show the extra distance and the sun % for the chosen route next to the shortest route. Keep the "No sunnier route within 1.6× distance" message.
- PWA: web app manifest (name "Sun Walk", theme colour, start URL), an original simple sun icon you generate (several sizes, including Apple touch icon), and a service worker that caches the app shell and network files, and caches each day's sun map after first use. It should still open offline for already-loaded days.
- About panel: how it works in plain words, data credits (© OpenStreetMap contributors, ODbL; USGS 3DEP LiDAR 2021), known limits (2021 LiDAR plus patched new buildings, guessed tree values, no Cambridge yet), and a note that it's a fun personal project.

## Step 5 — Ready to publish
- `.gitignore`: keep large rasters, caches, LiDAR, `.venv`, `.claude/` and logs out of git. Make sure everything in `site/` is committed and that no single file exceeds 50 MB.
- Privacy check before any push: scan the repo and its history for secrets, tokens, email addresses, personal paths (like /Users/...) and anything personal. Clean the working tree; if anything sensitive is in history, list it in DEPLOY.md rather than rewriting history yourself.
- Add `.github/workflows/pages.yml` that deploys the `site/` folder to GitHub Pages on every push to main (actions/upload-pages-artifact + actions/deploy-pages).
- A public-facing README.md: what it is, a screenshot render, how to use it, how it works, credits, and how to run it locally.
- You can't push from this sandbox. Write DEPLOY.md with the exact steps for me: create a public GitHub repo named `sun-walk`, add the remote, push, and in the repo's Settings → Pages set Source to "GitHub Actions". Include how to update the site later (just commit and push) and how to install it on iPhone (Share → Add to Home Screen) and Android.

## Step 6 — Check it
- All tests pass, including the new JS-vs-Python test.
- Serve `site/` with a static file server in node or Python and run the page's JavaScript against it the way you did before (load, locate, plan, switch day, offline reload of a cached day).
- Render `out/deploy_mobile_mock.png` showing the page layout at phone size if you can produce it without a browser; otherwise skip it and say so.

## Finish
Add a "Deploy" section to SUMMARY.md: site size, per-day file size, time step and window chosen, JS router speed, patched buildings, and anything I need to check on my phone.
