# thelivecompanion.com

Static website for the Live Guide Companion iPhone app (a Things We See companion): home (promo), privacy, and the public city event lists under /live/ (e.g. /live/albuquerque.json). Plain HTML and CSS. No tracking. Hosted on GitHub Pages. Same layout as thefilmcompanion.com and thingswesee.com.

- The home page has the shared private-testing password screen (gate.js). Privacy and /live/ stay open.
- /live/*.json is built off the phone by the list builder in ~/Developer/LiveCompanion/builder. It's the same file for everyone; the app downloads it and filters on the phone.
- App code: ~/Developer/LiveCompanion. Shared design: ~/Developer/CompanionKit/DESIGN.md.
