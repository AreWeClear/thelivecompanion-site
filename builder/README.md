# List builder

Builds one events file per city from public venue and city calendars. The phone downloads that file; it never contacts these sources.

    python3 -I build.py albuquerque

- `cities/<city>.json`: the sources for a city (name, kind, url, default type, venue).
- `out/<city>.json`: the file to publish (events with source, last checked, status new / changed / listed / gone).
- `state/<city>.json`: memory between runs, used to spot new, changed and no-longer-listed events.
- Readers: `ics` (calendar feeds), `tribe` (WordPress The Events Calendar), `jsonld` (schema.org Event on a page), plus page readers for sites without a feed (`popejoy`, `hyenas`).

Rules: public pages and feeds only; no logins, no hidden or token-gated APIs; a site that refuses (403, connection refused) is left out; one request at a time.
