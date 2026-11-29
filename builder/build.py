"""Live Companion list builder (first version, 2026-11-27).

Reads public venue and city calendars for one city, merges them, compares with the
last run (new / changed / no longer listed) and writes one file per city.
The phone downloads that file; it never contacts these sources itself.

Run:  python3 -I build.py albuquerque
Out:  out/<city>.json   (published file)   state/<city>.json (memory between runs)
Only stdlib. Polite: one request at a time, identifies itself, no logins, no hidden APIs (a site's own public event data, as its events page loads it, is fine).
"""
import sys, json, re, html, time, datetime as dt, urllib.request, urllib.parse, pathlib, hashlib

HERE = pathlib.Path(__file__).resolve().parent
UA = {"User-Agent": "LiveCompanion-listbuilder/0.1 (+https://thingswesee.com)"}
TODAY = dt.date.today()
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}


def get(url):
    time.sleep(0.7)  # one at a time, gently
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


# ---------- readers (one per kind of calendar) ----------

def read_ics(src):
    """iCal feed(s). Options: "urls" (several feeds, read "gap" seconds apart, as a site's robots.txt asks),
    "keep_cats" / "drop_cats" (keep an event only if it has one of keep_cats and none of drop_cats),
    "cat_types" (category -> event type)."""
    out = []
    for i, url in enumerate(src.get("urls") or [src["url"]]):
        if i:
            time.sleep(src.get("gap", 0))
        out += ics_events(get(url), src)
    return out


def ics_events(text, src):
    text = text.replace("\r\n ", "").replace("\n ", "")
    keep, drop = set(src.get("keep_cats") or []), set(src.get("drop_cats") or [])
    out = []
    for blk in text.split("BEGIN:VEVENT")[1:]:
        f = {}
        for line in blk.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                f.setdefault(k.split(";")[0], v.strip())
        start = f.get("DTSTART", "")
        m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?", start)
        if not m:
            continue
        cats = {c.strip() for c in f.get("CATEGORIES", "").replace("\\,", "\x00").split(",") if c.strip()}
        if keep and not cats & keep or cats & drop:
            continue
        y, mo, d, hh, mi = m.groups()
        when = f"{y}-{mo}-{d}" + (f"T{hh}:{mi}" if hh else "")
        if hh and start.endswith("Z"):  # UTC: turn into the city's local time (TZ is set by the workflow)
            when = dt.datetime(int(y), int(mo), int(d), int(hh), int(mi), tzinfo=dt.timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M")
        e = dict(uid=f.get("UID"), title=clean(f.get("SUMMARY", "").replace("\\,", ",")), start=when,
                 url=f.get("URL"), venue=clean(f.get("LOCATION", "").replace("\\,", ",")) or src.get("venue"))
        for c, t in (src.get("cat_types") or {}).items():
            if c in cats:
                e["type_hint"] = t
                break
        out.append(e)
    return out


def read_tribe(src):
    """WordPress 'The Events Calendar' public REST endpoint."""
    url = src["url"].rstrip("/") + "/wp-json/tribe/events/v1/events?per_page=50&start_date=" + TODAY.isoformat()
    out = []
    while url:
        d = json.loads(get(url))
        for e in d.get("events", []):
            v = e.get("venue") or {}
            out.append(dict(uid=str(e["id"]), title=clean(e["title"]),
                            start=e["start_date"][:16].replace(" ", "T"), end=e["end_date"][:16].replace(" ", "T"),
                            url=e.get("website") or e.get("url"), info=e.get("url"),
                            venue=clean(v.get("venue")) if isinstance(v, dict) else src.get("venue"),
                            cats=[c["name"] for c in e.get("categories", [])], price=clean(e.get("cost")),
                            image_src=(e.get("image") or {}).get("url") if isinstance(e.get("image"), dict) else None,
                            hint=clean(e.get("description"))[:600]))
        url = d.get("next_rest_url")
    return out


def jsonld_events(page):
    found = []
    for blk in re.findall(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', page, re.S):
        try:
            data = json.loads(blk.strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                t = x.get("@type")
                t = t if isinstance(t, list) else [t]
                if any(isinstance(i, str) and i.endswith("Event") for i in t):
                    found.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (list, dict)))
            elif isinstance(x, list):
                stack.extend(x)
    return found


def read_jsonld(src):
    """schema.org events on a page. "follow": the page only lists shows (an ItemList), so read each show's own page."""
    page, events = get(src["url"]), []
    if src.get("follow"):
        links = list(dict.fromkeys(re.findall(r'"url":\s*"(%s[^"#?]+)"' % re.escape(src["follow"]), page)))[:src.get("max", 40)]
        for u in links:
            try:
                events += jsonld_events(get(u))
            except Exception:
                pass
    else:
        events = jsonld_events(page)
    out = []
    for e in events:
        loc = e.get("location") or {}
        loc = loc[0] if isinstance(loc, list) and loc else loc
        offers = e.get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        uid = (e.get("url") or e.get("name") or "") + ("#" + str(e.get("startDate", ""))[:16] if src.get("follow") else "")  # one show page, several showtimes
        img = e.get("image")
        img = (img[0] if isinstance(img, list) and img else img)
        img = img.get("url") if isinstance(img, dict) else img
        out.append(dict(uid=uid, title=clean(e.get("name")), image_src=img if isinstance(img, str) else None,
                        start=str(e.get("startDate", ""))[:16], end=str(e.get("endDate", ""))[:16],
                        url=(offers.get("url") if isinstance(offers, dict) else None) or e.get("url"), info=e.get("url"),
                        venue=clean(loc.get("name")) if isinstance(loc, dict) else None, hint=clean(e.get("description"))[:600]))
    return out


def read_popejoy(src):
    """Popejoy (Carbonhouse site): the events page sometimes arrives without its list,
    so also read the season pages, retry once, and merge."""
    blocks = []
    for u in [src["url"]] + src.get("also", []):
        for attempt in (1, 2):
            got = re.split(r'<div class="eventItem ', get(u))[1:]
            if got:
                blocks += got
                break
            time.sleep(3)
    out, seen = [], set()
    for b in blocks:
        title = re.search(r'<h3 class="title[^"]*">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        date = re.search(r'class="date[^"]*" aria-label="([^"]+)"', b)
        tix = re.search(r'href="([^"]+)"[^>]*class="tickets', b)
        if not (title and date):
            continue
        if title.group(1) + date.group(1) in seen:
            continue
        seen.add(title.group(1) + date.group(1))
        out.append(dict(uid=title.group(1), title=clean(title.group(2)), start=parse_date(date.group(1)),
                        date_text=date.group(1), url=html.unescape(tix.group(1)) if tix else title.group(1),
                        info=title.group(1), venue=src.get("venue")))
    return out


def read_carbonhouse(src):
    """Carbonhouse venue sites (performing arts centers and arenas: PPAC, Amica Mutual Pavilion, RI Convention Center).
    Reads the events page and its "load more" pages (the same public pages the button loads), and each show's
    listed showtimes. Falls back to the date range when a show lists no showtimes."""
    base = src["url"].split("/events")[0]
    first = get(src["url"])
    for _ in range(2):  # the page sometimes arrives without its list (as Popejoy's does): try again
        if "eventItem" in first:
            break
        time.sleep(4)
        first = get(src["url"])
    if "eventItem" not in first:  # rather fail (and keep last run's events) than publish only the later pages
        raise ValueError("events page arrived without its list")
    pages, offset = [first], 12
    while offset <= 240:
        try:
            more = json.loads(get(f"{base}/events/events_ajax/{offset}?category=0&venue=0&team=0&per_page=12&came_from_page=event-list-page"))
        except Exception:
            break
        if "eventItem" not in (more or ""):
            break
        pages.append(more)
        offset += 12
    out, seen = [], set()
    for b in (blk for pg in pages for blk in re.split(r'<div class="eventItem ', pg)[1:]):
        title = re.search(r'<h3 class="title[^"]*">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not title:
            continue
        info, name = title.group(1), clean(title.group(2))
        tix = re.search(r'<a href="([^"]+)"[^>]*class="tickets', b)
        url = html.unescape(tix.group(1)) if tix else info
        when = []
        for item in re.split(r'class="listItem ', b)[1:]:
            d = re.search(r'class="m-date__singleDate">(.*?)</span>\s*</span>', item, re.S)
            t = re.search(r'class="time cell">\s*([^<]*)', item)
            if not d:
                continue
            d, t = d.group(1), t.group(1) if t else ""
            day = parse_date(clean(d))
            if day:
                tm = parse_time(t or "")
                when.append(day + (f"T{tm}" if tm else ""))
        if not when:
            dtext = re.search(r'<div class="date[^"]*"[^>]*?(?:aria-label="([^"]+)")?>(.*?)</div>', b, re.S)
            text = (dtext.group(1) or clean(dtext.group(2))) if dtext else ""
            start, end = parse_run(text)
            if not start:
                continue
            when, run_end = [start], end
        else:
            run_end = None
        for w in sorted(set(when)):
            if (info, w) in seen:
                continue
            seen.add((info, w))
            thumb = re.search(r'<img src="([^"]+)"', b)
            out.append(dict(uid=f"{info}#{w}", title=name, start=w, end=run_end, url=url, info=info, venue=src.get("venue"),
                            image_src=html.unescape(thumb.group(1)) if thumb else None,
                            hint=clean((re.search(r'<h4 class="tagline">(.*?)</h4>', b, re.S) or [None, ""])[1])))
    return out


def read_rhp(src):
    """Rockhouse Partners (RHP) WordPress event lists, used by many music clubs and theatres (The Strand).
    Reads the list and its next pages ("page/2/" ...)."""
    base = src["url"].rstrip("/") + "/"
    out, seen = [], set()
    for n in range(1, src.get("pages", 6) + 1):
        try:
            page = get(base if n == 1 else f"{base}page/{n}/")
        except Exception:
            break
        blocks = re.split(r'class="rhp-event-thumb"', page)[1:]
        if not blocks:
            break
        for b in blocks:
            t = re.search(r'id\s*=\s*"eventTitle"[^>]*href="([^"]+)"[^>]*>\s*<h2[^>]*>(.*?)</h2>', b, re.S)
            d = re.search(r'id\s*=\s*"eventDate"[^>]*>(.*?)</div>', b, re.S) or re.search(r'class="[^"]*singleEventDate[^"]*"[^>]*>(.*?)</div>', b, re.S)
            if not (t and d):
                continue
            day = parse_date(clean(d.group(1)))
            tm = parse_time(clean((re.search(r'rhp-event__time-text--list">(.*?)</span>', b, re.S) or [None, ""])[1]).replace("Doors", "x"))
            tix = re.search(r'rhp-event-cta[^>]*>\s*<a [^>]*href="([^"]+)"', b, re.S)
            cost = clean((re.search(r'rhp-event__cost-text--list">(.*?)</span>', b, re.S) or [None, ""])[1])
            if not day or (t.group(1), day) in seen:
                continue
            seen.add((t.group(1), day))
            img = re.search(r'<img src="([^"]+)"[^>]*eventListImage', b)
            out.append(dict(uid=t.group(1) + day, title=clean(t.group(2)), start=day + (f"T{tm}" if tm else ""),
                            image_src=img.group(1) if img else None,
                            url=html.unescape(tix.group(1)) if tix else t.group(1), info=t.group(1), venue=src.get("venue"),
                            price=cost or None, hint=clean((re.search(r'rhp-event-notes-box[^>]*>(.*?)</div>', b, re.S) or [None, ""])[1])))
        if f"page/{n + 1}/" not in page:
            break
    return out


def read_squarespace(src):
    """Squarespace event pages: the page's own public JSON (add ?format=json), following "nextPage"."""
    root = re.match(r"https?://[^/]+", src["url"]).group(0)
    url, out = src["url"] + ("&" if "?" in src["url"] else "?") + "format=json", []
    for _ in range(src.get("pages", 4)):
        d = json.loads(get(url))
        for x in d.get("upcoming") or d.get("items") or []:
            if not x.get("startDate"):
                continue
            st = dt.datetime.fromtimestamp(int(x["startDate"]) / 1000)
            en = dt.datetime.fromtimestamp(int(x["endDate"]) / 1000) if x.get("endDate") else None
            loc = (x.get("location") or {}).get("addressTitle")
            link = root + x.get("fullUrl", "")
            out.append(dict(uid=x.get("id") or link, title=clean(x.get("title")), start=st.strftime("%Y-%m-%dT%H:%M"),
                            end=en.strftime("%Y-%m-%d") if en and en.date() != st.date() else None, url=x.get("sourceUrl") or link,
                            info=link, venue=clean(loc) or src.get("venue"), cats=[str(c) for c in x.get("categories") or []],
                            image_src=(x.get("assetUrl") + "?format=500w") if x.get("assetUrl") else None,
                            hint=clean(x.get("excerpt"))[:600]))
        pg = d.get("pagination") or {}
        if not (pg.get("nextPage") and pg.get("nextPageUrl")) or not d.get("upcoming") is None:
            break
        url = root + pg["nextPageUrl"] + "&format=json"
    return out


def read_hyenas(src):
    """Hyena's city page (Webflow): each show = name, 'Month D, YYYY', 'h:mm pm', city, Tixr link.
    Read backwards from each ticket link to the show's name and date."""
    page = get(src["url"])
    out, seen = [], set()
    for m in re.finditer(r'href="(https://(?:www\.)?tixr\.com/e/\d+)"', page):
        link = m.group(1)
        back = page[max(0, m.start() - 3000):m.start()]
        cut = back.rfind("tixr.com/e/")  # don't reach into the previous show
        back = back[cut + 1:] if cut >= 0 else back
        text = clean(back.replace("</", " </"))
        name = re.findall(r'<h[1-4][^>]*>(.*?)</h[1-4]>|class="showcard__name[^"]*">(.*?)</', back, re.S)
        date = re.findall(r"([A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})", text)
        tm = re.findall(r"(\d{1,2}):(\d{2})\s*([ap])m", text, re.I)
        city = src.get("city_word", "Albuquerque")
        if not (name and date) or city.lower() not in text.lower()[-400:]:
            continue
        title = clean(next(a or b for a, b in reversed(name) if (a or b).strip()))
        day = parse_date(date[-1])
        if tm and day:
            h, mi, ap = tm[-1]
            day += f"T{(int(h) % 12) + (12 if ap.lower() == 'p' else 0):02d}:{mi}"
        if (link, day) in seen:
            continue
        seen.add((link, day))
        out.append(dict(uid=link.rsplit("/", 1)[1] + ":" + (day or ""), title=title, start=day,
                        url=link, venue=src.get("venue")))
    return out


def parse_date(text):
    """'December 11 2026', 'Nov 28, 2026', 'November 27 to November 29 2026' -> first date."""
    m = re.search(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?", text or "")
    if not m:
        return None
    mon = next((n for k, n in MONTHS.items() if k.startswith(m.group(1).lower()[:3])), None)
    if not mon:
        return None
    year = int(m.group(3) or re.search(r"\d{4}", text).group(0) if re.search(r"\d{4}", text) else TODAY.year)
    d = dt.date(year, mon, int(m.group(2)))
    if not m.group(3) and not re.search(r"\d{4}", text) and d < TODAY - dt.timedelta(days=60):
        d = d.replace(year=year + 1)
    return d.isoformat()


def parse_time(text):
    """'8 PM', '7pm', '8:00PM', '02:00 PM' -> 'HH:MM' (first one found)."""
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", text or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return f"{h:02d}:{m.group(2) or '00'}"


def parse_run(text):
    """'August 28-30, September 4-6, 10-13, 2026' -> (first day, last day)."""
    start = parse_date(text)
    months = list(re.finditer(r"\b(" + "|".join(k[:3] for k in MONTHS) + r")[a-z]*\.?\s+\d", text or "", re.I))
    if not (start and months):
        return start, None
    last = months[-1]
    nums = [int(n) for n in re.findall(r"\b(\d{1,2})\b", text[last.start():])]
    yr = re.search(r"\d{4}", text)
    end = parse_date(last.group(1) + " " + str(nums[-1]) + (" " + yr.group(0) if yr else ""))
    return start, end if end and end >= start else None


def read_cards(src):
    """Generic page reader. The city file gives regexes:
    split = where each event block starts; title/date/time/link/ticket = regex with one group,
    searched inside the block. Optional run=true for 'Performances: Aug 28-30, Sep 4-6, 2026'."""
    page = get(src["url"])
    out = []
    for b in re.split(src["split"], page)[1:]:
        def find(key):
            pat = src.get(key)
            m = re.search(pat, b, re.S | re.I) if pat else None
            return html.unescape(m.group(1)).strip() if m else None
        title, date_text = clean(find("title")), clean(find("date"))
        if not (title and date_text):
            continue
        if src.get("run"):
            start, end = parse_run(date_text)
        else:
            start, end = parse_date(date_text), None
        if not start:
            continue
        tm = parse_time(clean(find("time")) if src.get("time") else date_text)
        if tm and not src.get("run"):
            start += "T" + tm
        link, ticket, image = find("link"), find("ticket"), find("image")
        out.append(dict(uid=(link or "") + "|" + title + "|" + start[:10], title=title, start=start, end=end,
                        date_text=date_text, url=ticket or link or src.get("ticket_url") or src["url"],
                        info=link, venue=clean(find("venue_re")) or src.get("venue"), hint=clean(b[:1500])[:600], image_src=image))
    return out


def read_microdata(src):
    """Pages marked up with itemprop summary / startDate / endDate / url (City of Albuquerque)."""
    page = get(src["url"])
    out = []
    for b in re.split(r'itemtype="https?://(?:data-vocabulary|schema)\.org/Event"', page)[1:]:
        g = lambda p: (re.search(r'itemprop="%s"[^>]*>(.*?)<' % p, b, re.S) or [None, None])[1]
        title, start = clean(g("summary") or g("name")), (g("startDate") or "").strip()
        if not (title and start):
            continue
        url = clean(g("url"))
        loc = re.search(r'class="location">(.*?)<', b)
        out.append(dict(uid=url or title + start, title=title, start=start[:16], end=(g("endDate") or "").strip()[:16],
                        url=url, info=url, venue=clean(loc.group(1)) if loc else src.get("venue")))
    return out


def read_mec_rss(src):
    """WordPress Modern Events Calendar RSS feed (has mec:startDate)."""
    feed = get(src["url"])
    out = []
    for item in feed.split("<item>")[1:]:
        g = lambda tag: (re.search(r"<%s>(.*?)</%s>" % (tag, tag), item, re.S) or [None, None])[1]
        title, day = clean(g("title")), (g("mec:startDate") or "").strip()
        if not (title and day):
            continue
        tm = parse_time(g("mec:startHour") or "") or parse_time(title)
        out.append(dict(uid=g("guid") or g("link"), title=re.sub(r"\s*[–-]\s*\d{1,2}(:\d{2})?\s*[AP]M$", "", title, flags=re.I),
                        start=day + (f"T{tm}" if tm else ""), end=(g("mec:endDate") or "").strip() or None,
                        url=clean(g("link")), info=clean(g("link")), venue=src.get("venue"), hint=clean(g("description"))[:600]))
    return out


def read_hmt_links(src):
    """Any page that links to HoldMyTicket: read each linked event's public calendar file."""
    page = get(src["url"])
    ids = list(dict.fromkeys(re.findall(r"holdmyticket\.com/(?:tickets|event)/(\d+)", page)))[:40]
    out = []
    for i in ids:
        for e in read_ics(dict(url=f"https://holdmyticket.com/ics_single/{i}", venue=src.get("venue"))):
            e["uid"] = e.get("uid") or i
            out.append(e)
    return out


def read_announce(src):
    """One big annual event announced in a sentence on its own site,
    e.g. 'Balloon Fiesta is October 2-10, 2027'. The city file gives the title and a date regex."""
    text = clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", "", get(src["url"]), flags=re.S))
    m = re.search(src["date"], text, re.I)
    if not m:
        raise ValueError("announcement sentence not found; check the page")
    start, end = parse_run(m.group(1))
    return [dict(uid=src["title"] + (start or "")[:4], title=src["title"], start=start, end=end,
                 date_text=m.group(1), url=src.get("ticket_url") or src["url"], info=src["url"], venue=src.get("venue"))]


def saffire_call(base, method, body):
    """POST to a Saffire site's own events service (the same public data its events page loads; no login)."""
    time.sleep(0.7)
    req = urllib.request.Request(base.rstrip("/") + "/services/EventsService.asmx/" + method, data=json.dumps(body).encode(),
                                 headers={**UA, "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8", "replace"))["d"]


def read_saffire(src):
    """Saffire event sites (many state fairgrounds and expo centers use it).
    Options: "days" ahead (default 365), "drop_cats" / "cat_types" (category id -> leave out / event type),
    "own_places" (buildings people know by name, e.g. Tingley Coliseum; the rest count as the venue itself)."""
    base, venue = src["url"], src.get("venue")
    end = TODAY + dt.timedelta(days=src.get("days", 365))
    flt = dict(categoryID=0, tagID=0, keywords="", isFeatured="false", fanPicks="false", pastEvents="false",
               allEvents="true", memberEvents="false", memberOnly="false", showCategoryExceptionID=0,
               isolatedSchedule=0, customFieldFilters=[], searchInDescription=False)
    days = saffire_call(base, "GetEventDays", dict(flt, day="", startDate=TODAY.strftime("%m/%d/%Y"), endDate=end.strftime("%m/%d/%Y"),
                                                   currentUserItems="false", myPicks="false"))
    days = sorted(d for d in days if TODAY <= dt.datetime.strptime(d, "%m/%d/%Y").date() <= end)
    if not days:
        return []
    got = saffire_call(base, "GetEventDaysByList", dict(flt, dates=",".join(days), day=""))
    drop = {str(c) for c in src.get("drop_cats", [])}
    types = {str(k): v for k, v in (src.get("cat_types") or {}).items()}
    own = [o.lower() for o in src.get("own_places", [])]
    by_id = {}
    for day in got.get("Days", []):
        iso = dt.datetime.strptime(day["DateString"], "%m/%d/%Y").date().isoformat()
        for t in day.get("Times", []):
            tm = parse_time(t.get("TimeDisplay") or "")
            for it in t.get("Items", []):
                if it.get("IsPrivate") or it.get("IsMemberOnly"):
                    continue
                cats = [str(c["CategoryID"]) for c in it.get("CategoryMaps") or []]
                if drop & set(cats):
                    continue
                e = by_id.get(it["EventID"])
                if e:
                    e["last"] = max(e["last"], iso)
                    continue
                loc = ((it.get("Locations") or [{}])[0].get("DisplayName") or "").strip()
                mine = loc.lower() in own
                info = it.get("DetailURL") or base
                ext = (it.get("ExternalLink") or "").strip()
                by_id[it["EventID"]] = e = dict(
                    uid=str(it["EventID"]), title=clean(it["Name"]), start=iso + (f"T{tm}" if tm else ""), last=iso,
                    url=ext or info, info=info, venue=f"{loc}, {venue}" if loc and loc.lower() != (venue or "").lower() else venue,
                    place=loc if mine else venue, hint=clean(it.get("ShortDescription"))[:600],
                    image_src=None if "NoImage" in (it.get("ImageOrVideoThumbnailWithPath") or "NoImage") else it["ImageOrVideoThumbnailWithPath"],
                    type_hint=next((types[c] for c in cats if c in types), None))
    out, seen = [], set()
    for e in by_id.values():
        last = e.pop("last")
        if last != e["start"][:10]:
            e["end"] = last
        same = (e["start"][:10], e["place"], norm(e["title"]).replace("newmexico", "nm"))  # "NAGA New Mexico ..." = "NAGA NM ..."
        if same in seen:
            continue
        seen.add(same)
        out.append(e)
    return out


READERS = dict(ics=read_ics, tribe=read_tribe, jsonld=read_jsonld, popejoy=read_popejoy, hyenas=read_hyenas,
               cards=read_cards, microdata=read_microdata, mec_rss=read_mec_rss, hmt_links=read_hmt_links,
               announce=read_announce, saffire=read_saffire, carbonhouse=read_carbonhouse, rhp=read_rhp, squarespace=read_squarespace)

SELLERS = (r"https?://(?:www\.)?(?:ticketmaster\.com/[^\"'<> ]*event/|livenation\.com/event/|axs\.com/events/|etix\.com/ticket/|"
           r"holdmyticket\.com/(?:event|tickets)/|tixr\.com/(?:e/|groups/)|eventbrite\.com/e/|ticketweb\.com/event/|"
           r"[a-z0-9-]+\.evenue\.net/|ci\.ovationtix\.com/|universe\.com/events/)[^\"'<> ]+")


def find_tickets(got, src, prev):
    """For each event, open its page once and keep the first ticket seller's link as the ticket link
    (the page stays as "More info"). Remembered between runs, so each page is read only once."""
    known = {e.get("info"): e.get("url") for e in prev.values() if e.get("source") == src["name"] and e.get("info")}
    for e in got:
        page_url = e.get("info") or e.get("url")
        if not page_url or (e.get("url") and re.match(SELLERS, e["url"])):
            continue
        if page_url in known and known[page_url] and known[page_url] != page_url:
            e["url"] = known[page_url]
            continue
        try:
            m = re.search(SELLERS, get(page_url))
        except Exception:
            m = None
        if m:
            e["url"], e["info"] = html.unescape(m.group(0)), page_url


# ---------- types ----------

TYPE_WORDS = [
    ("film_live", r"\bin concert\b|live to (?:film|picture)|film (?:with|and) (?:live )?(?:orchestra|score)|silent film"),
    ("sports", r"football|basketball|baseball|soccer|hockey|lobos?\b|isotopes|nm united|wrestling|\bvs\.?\s"),
    ("comedy", r"comed|comic|stand-?up|funny|laugh|improv"),
    ("festival", r"festival|fest\b|fiesta|fair\b|market|crawl|christkindl"),
    ("family", r"\bfamily\b|\bfor kids\b|children|fraggle|puppet|disney"),
    ("theater", r"theat(?:er|re)|musical\b|cirque|\bplay\b|ballet|opera|christmas carol|broadway|nutcracker"),
    ("talk", r"lecture|talk\b|speaker|reading|dialogue|in conversation|live!$"),
    ("concert", r"concert|symphon|philharmonic|orchestra|band\b|music|jazz|piano|quartet"),
]


def guess_type(e, default, people):
    if e.get("type_hint"):  # the source's own category said what it is
        return e["type_hint"]
    title = " ".join([e.get("title", ""), " ".join(e.get("cats", []))]).lower()
    texts = (title,) if default in ("theater", "festival") else (title, (e.get("hint") or "").lower())
    for text in texts:
        for t, pat in TYPE_WORDS:
            if re.search(pat, text):
                return t
    if default in ("concert", "comedy", "other"):
        kind = performer_kind(e.get("title", ""), people)
        if kind:
            return kind
    return default


COMEDIAN = {"Q245068", "Q18545066", "Q11338576"}          # comedian, stand-up comedian, humorist
MUSIC = {"Q639669", "Q177220", "Q36834", "Q488205", "Q753110", "Q855091", "Q130857", "Q2252262",  # musician, singer, composer, singer-songwriter, songwriter, guitarist, DJ, rapper
         "Q215380", "Q5741069", "Q2088357", "Q9212979"}    # musical group, rock band, musical ensemble, musical duo


def performer_kind(title, people):
    """Look up the performer's name on Wikidata (free, no key) to tell comedians from musicians.
    Results are remembered in state/people.json so each name is asked once."""
    name = re.split(r"\s?[–—-]\s|:|\s+live\b|\s+w/?\s|\s+with\s|\s+feat|\s\|", title, flags=re.I)[0].strip()
    if not name or len(name) > 40 or name.isupper() and len(name.split()) > 3:
        return None
    if name in people:
        return people[name]
    kind = None
    try:
        q = urllib.parse.quote(name)
        found = json.loads(get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=en&type=item&limit=7&format=json"))
        same = [x for x in found.get("search", []) if x.get("label", "").lower() == name.lower()]
        descs = " | ".join(x.get("description", "") for x in same).lower()
        ids = [x["id"] for x in same][:4]
        if re.search(r"comedian|comic\b|humorist", descs):
            kind = "comedy"
        elif re.search(r"musician|singer|band\b|rapper|\bdj\b|musical group|music group|duo|guitarist|composer", descs):
            kind = "concert"
        elif ids:
            ents = json.loads(get(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(ids)}&props=claims&format=json"))["entities"]
            for ent in ents.values():
                vals = {c["mainsnak"].get("datavalue", {}).get("value", {}).get("id")
                        for p in ("P106", "P31") for c in ent.get("claims", {}).get(p, [])}
                if vals & COMEDIAN:
                    kind = "comedy"; break
                if vals & MUSIC:
                    kind = "concert"; break
    except Exception:
        return None
    people[name] = kind
    return kind


# ---------- genres, labels, places ----------

GENRES = [  # bucket shown in the app, and words that put an act in it (Wikidata genre names or the title)
    ("Rock", r"\brock\b|grunge|alternative|indie|britpop|garage"),
    ("Pop", r"\bpop\b(?!-up)|boy band|girl group|dance-pop|synth-?pop|k-pop"),
    ("Country", r"country|honky|bluegrass|western swing|red dirt"),
    ("Hip-hop & Rap", r"hip.?hop|\brap\b|trap music|gangsta|drill"),
    ("R&B & Soul", r"r&b|rhythm and blues|\bsoul\b|funk|motown|gospel"),
    ("Latin", r"latin|regional mexican|mariachi|norte[nñ]o|banda|cumbia|ranchera|reggaeton|tejano|salsa|bachata|corrido|flamenco"),
    ("Jazz & Blues", r"jazz|blues|swing|big band|bebop"),
    ("Electronic & Dance", r"electronic|edm|house music|techno|dubstep|drum and bass|trance|\brave\b|\bdj\b|bass music"),
    ("Metal & Punk", r"metal|punk|hardcore|metalcore|deathcore|emo\b|screamo|thrash"),
    ("Folk & Americana", r"folk|americana|singer-songwriter|roots|celtic|dulcimer"),
    ("Classical", r"classical|symphon|philharmonic|orchestra|chamber music|opera|baroque|string quartet|choral|chorus|handbell|concert band|piano|violin|cello|grieg|beethoven|mozart|bach\b|tchaikovsky"),
    ("Tribute", r"tribute|\bexperience\b|salute to|music of\b|legacy of|re-?creat"),
]
LABELS = [
    ("Holiday", r"christmas|holiday|nutcracker|santa|hanukkah|chanukah|kwanzaa|luminaria|new year|noche de luces|winter wonderland|river of lights|carol"),
    ("Tribute", r"tribute|\bexperience\b|salute to|the music of\b"),
    ("Free", r"\bfree\b(?! form| fall| bird)"),
]
PLACE_WORDS = r"library|center|centre|theat|museum|hall|park|casino|auditorium|garden|church|plaza|gallery|club|bar|brewery"


def genre_lookup(name, cache):
    """An act's genres from Wikidata (P136), remembered in state/genres.json. Free, no key, nothing about any user."""
    if name in cache:
        return cache[name]
    names = []
    try:
        q = urllib.parse.quote(name)
        found = json.loads(get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=en&type=item&limit=7&format=json"))
        ids = [x["id"] for x in found.get("search", []) if x.get("label", "").lower() == name.lower()
               and re.search(r"musician|singer|band|rapper|\bdj\b|group|duo|guitarist|composer|orchestra|ensemble", x.get("description", ""), re.I)][:2]
        if ids:
            ents = json.loads(get(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(ids)}&props=claims&format=json"))["entities"]
            gids = list(dict.fromkeys(c["mainsnak"].get("datavalue", {}).get("value", {}).get("id")
                                      for ent in ents.values() for c in ent.get("claims", {}).get("P136", [])))
            gids = [g for g in gids if g][:12]
            if gids:
                labels = json.loads(get(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(gids)}&props=labels&languages=en&format=json"))["entities"]
                names = [v.get("labels", {}).get("en", {}).get("value", "") for v in labels.values()]
    except Exception:
        return []  # try again next run
    cache[name] = names
    return names


def add_genres_labels(e, cache):
    title = e.get("title") or ""
    text = (title + " " + (e.get("hint") or "")[:300]).lower()
    if e["type"] in ("concert", "film_live"):
        acts = [a.strip() for a in re.split(r"\s[*|/]\s|\s+w/?\s|\s+with\s|,\s|\s+feat\.?|\s+&\s(?=[A-Z])", re.split(r":\s|\s[–—-]\s", title)[0]) if a.strip()][:3]
        wd = " | ".join(g for a in acts if 2 < len(a) <= 40 for g in genre_lookup(a, cache)).lower()
        found = [g for g, pat in GENRES if re.search(pat, wd) or re.search(pat, title.lower())]
        if not found:  # the event's own description, then the source's usual style (e.g. the Philharmonic is Classical)
            found = [g for g, pat in GENRES if re.search(pat, (e.get("hint") or "")[:400].lower())][:2] or list(e.get("src_genres") or [])
        e["genres"] = found or None
    e["tags"] = [t for t, pat in LABELS if re.search(pat, text) or (t == "Free" and re.search(r"\bfree\b", (e.get("price") or "").lower()))] or None


def place_name(venue):
    """'Children's Room, Cherry Hills Library' -> 'Cherry Hills Library'; 'Hyena's Comedy Nightclub, Winrock' stays."""
    v = re.sub(r"\s+", " ", venue or "").strip(" ,")
    v = re.sub(r"^[A-Z][\w&' ]{1,30} Presents\s*[-–—:]\s*", "", v)  # "AEG Presents - The Mission Ballroom" -> "The Mission Ballroom"
    parts = [p.strip() for p in v.split(",") if p.strip()]
    if len(parts) > 1 and re.search(PLACE_WORDS, parts[-1], re.I) and not re.search(r"\d", parts[-1]):
        return parts[-1]
    return v or None


# ---------- build ----------

def fingerprint(e):
    return hashlib.sha1(f"{e.get('title')}|{e.get('start')}|{e.get('venue')}".encode()).hexdigest()[:12]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def build(city):
    global TODAY
    cfg = json.loads((HERE / "cities" / f"{city}.json").read_text())
    if cfg.get("tz"):  # each city's times in its own time zone
        import os
        os.environ["TZ"] = cfg["tz"]
        time.tzset()
        TODAY = dt.date.today()
    state_path = HERE / "state" / f"{city}.json"
    prev = json.loads(state_path.read_text()) if state_path.exists() else {}
    now = dt.datetime.now().isoformat(timespec="minutes")
    people_path = HERE / "state" / "people.json"
    people = json.loads(people_path.read_text()) if people_path.exists() else {}
    events, report = {}, []
    for src in cfg["sources"]:
        if not src.get("on", True):
            continue
        try:
            got = READERS[src["kind"]](src)
            if src.get("skip"):  # e.g. leave out council and board meetings
                got = [e for e in got if not re.search(src["skip"], e.get("title") or "", re.I)]
            if src.get("skip_url"):  # e.g. City departments that only list meetings
                got = [e for e in got if not re.search(src["skip_url"], e.get("url") or "", re.I)]
            if src.get("find_ticket"):  # feed links to the venue's page; find the real ticket seller's link on it
                find_tickets(got, src, prev)
            for pat, place in (src.get("url_venues") or {}).items():  # feed has no place: name it from the link
                for e in got:
                    if not e.get("venue") and re.search(pat, e.get("url") or ""):
                        e["venue"] = place
            report.append(dict(source=src["name"], ok=True, found=len(got)))
        except Exception as ex:
            report.append(dict(source=src["name"], ok=False, error=str(ex)[:120]))
            # keep this source's events from last time, so one bad run doesn't "cancel" them
            for k, e in prev.items():
                if e["source"] == src["name"] and e["status"] != "gone":
                    events[k] = e
            continue
        for e in got:
            if not e.get("start") or e["start"][:10] < TODAY.isoformat() and (e.get("end") or e["start"])[:10] < TODAY.isoformat():
                continue
            key = f"{src['name']}:{e['uid']}"
            if src.get("genres"):
                e["src_genres"] = src["genres"]
            e.update(id=hashlib.sha1(key.encode()).hexdigest()[:16], source=src["name"],
                     source_page=src.get("page") or src["url"], type=guess_type(e, src.get("type", "other"), people),
                     venue=e.get("venue") or src.get("venue"), checked=now)
            old = prev.get(key)
            e["first_seen"] = old["first_seen"] if old else now
            e["status"] = "new" if not old else ("changed" if old.get("fp") != fingerprint(e) else
                                                 ("new" if old["status"] == "new" and old["first_seen"] > (dt.datetime.now() - dt.timedelta(days=7)).isoformat() else "listed"))
            if re.search(r"^\s*(cancel+ed|postponed)\b|\((cancel+ed|postponed)\)|\b(cancel+ed|postponed)\s*[:!-]", e["title"], re.I):
                e["status"] = "cancelled"
            e["fp"] = fingerprint(e)
            events[key] = e
    for k, e in prev.items():  # gone = was listed, now missing, still in the future
        if k not in events and e["start"][:10] >= TODAY.isoformat() and any(r["ok"] and r["source"] == e["source"] for r in report):
            e["status"] = "gone"
            events[k] = e
    # merge duplicates across sources (same day + similar title): keep the first, remember the other source
    seen = {}
    has_seller = lambda e: 0 if e.get("url") and re.match(SELLERS, e["url"]) else 1
    for k, e in sorted(events.items(), key=lambda kv: (has_seller(kv[1]), kv[1]["source"])):
        dkey = (e["start"][:10], norm(e["title"])[:18])
        if dkey in seen and seen[dkey]["source"] == e["source"] and seen[dkey]["start"] != e["start"]:
            dkey = dkey + (e["start"],)  # same act, two shows the same night: keep both
        if dkey in seen and e["status"] != "gone":
            if e["source"] != seen[dkey]["source"] and e["source"] not in seen[dkey].get("also_on", []):
                seen[dkey].setdefault("also_on", []).append(e["source"])
            e["dupe_of"] = seen[dkey]["id"]
        else:
            seen[dkey] = e
    # second pass: same place, same start time, one title inside the other ("An Evening with Keller Williams" / "Keller Williams")
    at = {}
    for k, e in sorted(events.items(), key=lambda kv: (has_seller(kv[1]), kv[1]["source"])):
        if e.get("dupe_of") or e["status"] == "gone" or len(e["start"]) <= 10:
            continue
        slot = (e["start"], norm(e.get("venue") or "")[:10])
        t = norm(e["title"])
        for other in at.get(slot, []):
            o = norm(other["title"])
            if other["source"] != e["source"] and min(len(t), len(o)) >= 6 and (t in o or o in t):
                if e["source"] not in other.get("also_on", []):
                    other.setdefault("also_on", []).append(e["source"])
                e["dupe_of"] = other["id"]
                break
        else:
            at.setdefault(slot, []).append(e)
    # third pass: different sources, same first day, titles that share most of their words
    # ("26th Annual Rio Grande Arts & Crafts Holiday Festival" / "Rio Grande Arts and Crafts Festival")
    STOP = {"annual", "presents", "with", "featuring", "live", "show", "tour", "event", "edition", "the", "and"}
    words = lambda t: {w for w in re.findall(r"[a-z]{4,}", (t or "").lower()) if w not in STOP}
    firsts = {}
    for k, e in sorted(events.items(), key=lambda kv: (has_seller(kv[1]), kv[1]["source"])):
        if e.get("dupe_of") or e["status"] == "gone":
            continue
        w = words(e["title"])
        for other in firsts.get(e["start"][:10], []):
            ow = words(other["title"])
            both = w & ow
            if other["source"] != e["source"] and len(both) >= 3 and len(both) >= 0.75 * min(len(w), len(ow)):
                if e["source"] not in other.get("also_on", []):
                    other.setdefault("also_on", []).append(e["source"])
                e["dupe_of"] = other["id"]
                break
        else:
            firsts.setdefault(e["start"][:10], []).append(e)
    # genres, labels and the place each event is at
    genres_path = HERE / "state" / "genres.json"
    gcache = json.loads(genres_path.read_text()) if genres_path.exists() else {}
    for e in events.values():
        if not e.get("dupe_of"):
            add_genres_labels(e, gcache)
            e["place"] = e.get("place") or place_name(e.get("venue"))
    # the city's places: every place we've seen, kept for a year after its last listing, so the list grows
    places_path = HERE / "state" / f"{city}-places.json"
    places = json.loads(places_path.read_text()) if places_path.exists() else {}
    for e in events.values():
        if e.get("dupe_of") or not e.get("place") or e["status"] == "gone":
            continue
        p = places.setdefault(e["place"], {"name": e["place"], "first_seen": now})
        p["last_seen"] = now
        p.setdefault("sources", [])
        if e["source"] not in p["sources"]:
            p["sources"].append(e["source"])
    year_ago = (dt.datetime.now() - dt.timedelta(days=365)).isoformat()
    places = {k: v for k, v in places.items() if v["last_seen"] >= year_ago}
    # source health: count runs in a row where a source failed or found nothing, so a broken or changed site shows up
    health_path = HERE / "state" / f"{city}-health.json"
    health = json.loads(health_path.read_text()) if health_path.exists() else {}
    for r in report:
        h = health.setdefault(r["source"], {"bad_runs": 0})
        bad = not r["ok"] or (r.get("found") == 0 and not next((s.get("seasonal") for s in cfg["sources"] if s["name"] == r["source"]), False))
        h["bad_runs"] = h["bad_runs"] + 1 if bad else 0
        if not bad:
            h["last_good"] = now
        r["bad_runs"] = h["bad_runs"]
    health = {k: v for k, v in health.items() if any(r["source"] == k for r in report)}
    state_path.parent.mkdir(exist_ok=True)
    health_path.write_text(json.dumps(health, indent=1, sort_keys=True))
    genres_path.write_text(json.dumps(gcache, indent=1, sort_keys=True))
    places_path.write_text(json.dumps(places, indent=1, sort_keys=True))
    state_path.write_text(json.dumps(events, indent=1))
    people_path.write_text(json.dumps(people, indent=1, sort_keys=True))
    kinds = {s["name"]: s["kind"] for s in cfg["sources"]}
    for e in events.values():  # a line or two from the listing, from sources that carry a real description
        h = e.get("hint") or ""
        e["about"] = (h[:280].rsplit(" ", 1)[0] + "…" if len(h) > 280 else h) if kinds.get(e["source"]) in ("jsonld", "tribe", "squarespace", "mec_rss", "saffire") and len(h) > 30 else None
    mirror_images(city, [e for e in events.values() if not e.get("dupe_of") and e["status"] != "gone"])
    public = sorted((dict((f, e.get(f)) for f in ("id", "title", "start", "end", "venue", "type", "url", "info",
                                                   "price", "source", "source_page", "status", "first_seen", "checked", "also_on",
                                                   "place", "genres", "tags", "about", "image"))
                     for e in events.values() if not e.get("dupe_of")), key=lambda e: e["start"])
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    (out / f"{city}.json").write_text(json.dumps(dict(city=cfg["city"], built=now, sources=report, events=public,
                                                       places=sorted(places.values(), key=lambda p: p["name"].lower())), indent=1))
    return report, public


def mirror_images(city, events, days=120, width=400):
    """Copy each event's picture, made small, to our own site (live/img/<city>/), so the phone never loads anything
    from a venue's site. Only events in the next few months; pictures no longer used are deleted."""
    import shutil, subprocess, tempfile
    tool = shutil.which("magick") or shutil.which("convert") or shutil.which("sips")
    folder = HERE.parent / "live" / "img" / city
    if not tool:
        return
    folder.mkdir(parents=True, exist_ok=True)
    horizon = (TODAY + dt.timedelta(days=days)).isoformat()
    used = set()
    for e in events:
        src = e.get("image_src")
        if not src or not src.startswith("http") or e["start"][:10] > horizon:
            continue
        name = hashlib.sha1(src.encode()).hexdigest()[:16] + ".jpg"
        out = folder / name
        if not out.exists():
            try:
                time.sleep(0.4)
                with urllib.request.urlopen(urllib.request.Request(src, headers=UA), timeout=20) as r:
                    raw = r.read(6_000_000)
                with tempfile.NamedTemporaryFile(delete=False) as tmp:
                    tmp.write(raw)
                if tool.endswith("sips"):
                    subprocess.run([tool, "-s", "format", "jpeg", "-s", "formatOptions", "60", "--resampleWidth", str(width), tmp.name, "--out", str(out)],
                                   check=True, capture_output=True, timeout=60)
                else:
                    subprocess.run([tool, tmp.name + "[0]", "-resize", f"{width}x{width}>", "-strip", "-quality", "65", f"jpg:{out}"],
                                   check=True, capture_output=True, timeout=60)
                pathlib.Path(tmp.name).unlink(missing_ok=True)
            except Exception:
                out.unlink(missing_ok=True)
                continue
        used.add(name)
        e["image"] = f"https://thelivecompanion.com/live/img/{city}/{name}"
    for f in folder.glob("*.jpg"):
        if f.name not in used:
            f.unlink()


def write_index():
    """out/cities.json: every city the app can offer (published as live/cities.json, read by Live Guide and Things We See)."""
    cities = []
    for f in sorted((HERE / "cities").glob("*.json")):
        cfg, built = json.loads(f.read_text()), HERE / "out" / f.name
        info = json.loads(built.read_text()) if built.exists() else {}
        if cfg.get("listed", True) is False or not info:
            continue
        cities.append(dict(key=f.stem, name=cfg["city"], state=cfg.get("state"), lat=cfg.get("lat"), lon=cfg.get("lon"), tz=cfg.get("tz"),
                           file=f"https://thelivecompanion.com/live/{f.stem}.json", events=len(info.get("events", [])), built=info.get("built")))
    (HERE / "out" / "cities.json").write_text(json.dumps(dict(cities=cities), indent=1))
    return cities


if __name__ == "__main__":
    if sys.argv[1:] == ["--index"]:
        for c in write_index():
            print(f"  {c['key']:14} {c['name']}, {c['state']}  {c['events']} events")
        sys.exit()
    city = sys.argv[1] if len(sys.argv) > 1 else "albuquerque"
    report, events = build(city)
    for r in report:
        warn = f"   <- {r['bad_runs']} bad runs in a row, check this source" if r.get("bad_runs", 0) >= 4 else ""
        print(f"  {'ok ' if r['ok'] else 'ERR'} {r['source']:32} {r.get('found', r.get('error'))}{warn}")
    from collections import Counter
    print(f"{len(events)} events; by type {dict(Counter(e['type'] for e in events))}; by status {dict(Counter(e['status'] for e in events))}")
