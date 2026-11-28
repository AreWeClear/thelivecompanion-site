# thelivecompanion.com

Static website for the Live Guide Companion iPhone app (a Things We See companion): home (promo), privacy, and the public city event lists under /live/ (e.g. /live/albuquerque.json). Plain HTML and CSS. No tracking. Hosted on GitHub Pages. Same layout as thefilmcompanion.com and thingswesee.com.

- The home page has the shared private-testing password screen (gate.js). Privacy and /live/ stay open.
- /live/*.json is built off the phone by the list builder in ~/Developer/LiveCompanion/builder. It's the same file for everyone; the app downloads it and filters on the phone.
- App code: ~/Developer/LiveCompanion. Shared design: ~/Developer/CompanionKit/DESIGN.md.

## City lists (builder)
- `builder/` is the list builder (moved here from ~/Developer/LiveCompanion on 2026-11-28). `builder/cities/<city>.json` lists the sources; `builder/state/` is its memory between runs (committed).
- `.github/workflows/build-lists.yml` runs it every 6 hours on GitHub and commits `live/<city>.json` when anything changed. Rebuild on demand: repo → Actions → Build city lists → Run workflow.
- To run on the Mac: `python3 -I builder/build.py albuquerque`, then copy `builder/out/albuquerque.json` to `live/` (and to the app's `assets/cities/` for the copy bundled in the next build). Pull first so the state isn't out of date.
