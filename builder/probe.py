"""Probe a site for a usable event feed (WordPress Events Calendar REST, iCal, JSON-LD) and name its event platform.
Usage: python3 -I probe.py <name> <base_url> [page_url]"""
import sys, json, re, urllib.request, ssl
UA = {"User-Agent": "LiveCompanion-listbuilder/0.1 (event calendar reader)"}
def get(url, n=600000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20)
        return r.status, r.read(n).decode("utf-8", "replace")
    except Exception as e:
        return getattr(e, "code", None) or str(e)[:60], ""
def jsonld_events(html):
    out = []
    for blk in re.findall(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', html, re.S):
        try: d = json.loads(blk.strip())
        except Exception: continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                t = x.get("@type"); t = t if isinstance(t, list) else [t]
                if any(isinstance(i, str) and i.endswith("Event") for i in t): out.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (list, dict)))
            elif isinstance(x, list): stack.extend(x)
    return out
name, base = sys.argv[1], sys.argv[2].rstrip("/")
page = sys.argv[3] if len(sys.argv) > 3 else base + "/events/"
res = []
s, b = get(base + "/wp-json/tribe/events/v1/events?per_page=50")
if s == 200 and b.lstrip().startswith("{"):
    try:
        d = json.loads(b); ev = d.get("events", [])
        res.append(f"TRIBE-REST total={d.get('total')} e.g. " + "; ".join(f"{e['title'][:40]} {e['start_date'][:10]}" for e in ev[:3]))
    except Exception: pass
s, b = get(page.rstrip("/") + "/?ical=1")
if "BEGIN:VEVENT" in b: res.append(f"ICAL ({page}?ical=1) events={b.count('BEGIN:VEVENT')}")
s, b = get(page)
ev = jsonld_events(b)
if ev: res.append(f"JSON-LD events={len(ev)} e.g. " + "; ".join(f"{str(e.get('name'))[:40]} {str(e.get('startDate'))[:10]}" for e in ev[:3]))
ics = re.findall(r'href="([^"]+(?:\.ics|ical=1|webcal:[^"]+|/ics/\d+)[^"]*)"', b)
if ics: res.append("ics links: " + " ".join(sorted(set(ics))[:3]))
# which event platform runs the site: one reader per platform serves every city that uses it
PLATFORMS = [("saffire (reader: saffire)", r"cdn\.saffire\.com|SITETHEME"), ("carbonhouse (like popejoy)", r"carbonhouse|eventItem "),
             ("LibCal (ics with cids)", r"libcal\.com"), ("Modern Events Calendar (mec_rss)", r"modern-events-calendar|mec-"),
             ("The Events Calendar (tribe)", r"tribe-events"), ("HoldMyTicket links (hmt_links)", r"holdmyticket\.com/(?:tickets|event)/"),
             ("CivicPlus/Granicus calendar (microdata or ics)", r"civicplus|granicus|/Calendar\.aspx"),
             ("Ticketmaster links (find_ticket)", r"ticketmaster\.com/[^\"]*event/"), ("Etix links (find_ticket)", r"etix\.com/ticket/")]
hits = [n for n, pat in PLATFORMS if re.search(pat, b)]
if hits: res.append("platform: " + ", ".join(hits))
print(f"{name:28} page={s}  " + (" | ".join(res) if res else "nothing machine-readable"))
