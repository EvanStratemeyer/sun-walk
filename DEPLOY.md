# Publishing Sun Walk on GitHub Pages

The app is the static folder `site/` (page, scripts, icons, service worker and ~300 MB of precomputed data). It needs no
server: GitHub Pages hosts it for free, and `.github/workflows/pages.yml` republishes it on every push to `main`.

Replace `YOUR-USERNAME` below with your GitHub username.

## 0. Before the first push: one privacy item in the history (please read)

The privacy scan found **no secrets, tokens, API keys, absolute paths (`/Users/...`) or other personal data in the files**.
It found one thing in the **git history**:

- **Every existing commit records your personal iCloud email address** as author and committer. That is the address in
  `git config user.email` on this Mac. The commits made during this deploy work use the same setting. Once the repository is
  public, anyone can read it from the history (`git log`, or by adding `.patch` to a commit URL).

Nothing was rewritten. Your options:

1. **Accept it**, then push as described below.
2. **Rewrite the author email before the first push** (the repo isn't published yet, so this is safe). Use your GitHub
   no-reply address, shown at github.com → Settings → Emails, of the form `ID+YOUR-USERNAME@users.noreply.github.com`:
   ```bash
   pip install git-filter-repo
   echo "Your Name <ID+YOUR-USERNAME@users.noreply.github.com> <the-old-address>" > ../mailmap.txt
   git filter-repo --mailmap ../mailmap.txt --force
   ```
3. Either way, for future commits in this repo:
   `git config user.email "ID+YOUR-USERNAME@users.noreply.github.com"`.
   Turn on "Block command line pushes that expose my email" (Settings → Emails) only *after* the history is clean,
   otherwise the first push will be refused.

Also public in the repo: `PROMPT.md`, `PROMPT_EXPAND.md` and `PROMPT_DEPLOY.md` (the build instructions for this project).
They hold nothing personal; delete them before pushing if you'd rather not publish them.

## 1. Create the repository

On github.com: **New repository** → name **`sun-walk`** → **Public** → leave "Add a README", ".gitignore" and "license" all
**unticked** (the repository must be empty) → **Create repository**.

(With the GitHub CLI instead: `gh repo create sun-walk --public`.)

## 2. Add the remote and push

```bash
cd ~/sun-walk
git remote add origin https://github.com/YOUR-USERNAME/sun-walk.git
git push -u origin main
```

The first push uploads about 300 MB (mostly `site/data/sun/`, 365 files of 0.5–1 MB; no file is over 2 MB), so it takes a few
minutes. If it fails with `RPC failed` / `HTTP 400` / `curl 92`, run `git config http.postBuffer 524288000` and push again,
or push over SSH (`git remote set-url origin git@github.com:YOUR-USERNAME/sun-walk.git`).

## 3. Turn on Pages

In the repository: **Settings → Pages → Build and deployment → Source: "GitHub Actions"**.

Then open the **Actions** tab. The first "Deploy site to GitHub Pages" run may have failed because Pages wasn't switched on
yet. Click it → **Re-run all jobs**, or use **Run workflow** on the workflow page. It takes 1–3 minutes. The site is then at

**https://YOUR-USERNAME.github.io/sun-walk/**

(The workflow's summary page shows the exact link.)

## Updating the site later

Commit and push to `main`; that's all. The workflow republishes `site/` in a couple of minutes.

- Phones pick up new page code on their next visit while online: the service worker fetches the page, scripts and
  `data/manifest.json` from the network first and only falls back to its copy when offline.
- Data files are versioned: `manifest.json` carries a `data_version` hash and the page asks for
  `network.bin?v=<hash>` and `sun/MM-DD.bin?v=<hash>`, so phones download new data only when it actually changed.
- Rebuilding the data (after new OSM or LiDAR, or a model change):
  ```bash
  .venv/bin/python -m scripts.patch_buildings          # newer buildings into the DSM (~25 s)
  .venv/bin/python -m scripts.build_site_data --force  # network + 365 sun maps (~25 min)
  .venv/bin/python -m pytest -q                        # includes the JS-vs-Python router test
  git add -A site && git commit -m "Rebuild site data" && git push
  ```
  Each full rebuild adds ~300 MB to the git history. GitHub is comfortable up to a few GB, but don't do it often.
  If the repo gets heavy, squash old data commits or move `site/data` to Git LFS or a release asset.

## Installing it on a phone

**iPhone (Safari):** open the site link → tap **Share** (square with an arrow) → **Add to Home Screen** → **Add**. It then
opens full-screen like an app. For "Use my location", allow location when asked. If you refused before:
Settings → Privacy & Security → Location Services → Safari Websites → While Using the App.

**Android (Chrome):** open the link → **⋮** menu → **Install app** (or **Add to Home screen**) → **Install**. Chrome may also
offer an install banner by itself.

**Offline:** the app, the walk network and every day you've opened are kept on the phone, so they work without signal. To
prepare a day offline, open it once while online (pick the date in the app). Map tiles you've already looked at are
cached too; unvisited areas show a blank map offline, but routing still works.

## Things to check on your phone after the first deploy

- The page loads and fits the Back Bay → Allston area. Walkways in sun show as yellow lines at the current time.
- "Use my location" asks for permission. Inside the area it sets A; outside it says you're outside the area.
- Tap a destination: the route is drawn and the sheet collapses to the result. Shortest / Some sun / Max sun switch routes.
- Change the date and time: the first time a day is opened it downloads its ~0.8 MB sun map.
- Install it to the home screen, turn on flight mode and reopen it: it should still open and plan on a day you've used.
