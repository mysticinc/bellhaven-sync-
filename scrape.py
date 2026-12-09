"""Step 1: scrape every Bellhaven community from the public website.

Crawls the paginated directory AND every /communities/<slug> link on the
homepage and About page, because some communities (e.g. newly acquired ones)
are only linked from the homepage and not from the directory.
"""
import html
import json
import re
import urllib.request

SITE = "https://analyst-assessment-production.up.railway.app"


def fetch(path):
    req = urllib.request.Request(SITE + path, headers={"User-Agent": "bellhaven-sync/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def community_links(page_html):
    return re.findall(r'href="(/communities/[a-z0-9-]+)"', page_html)


def discover_slugs():
    slugs = []
    # Directory pages. Stop when a page adds nothing new (the site clamps
    # out-of-range page numbers to the last page instead of returning 404).
    page = 1
    while True:
        found = community_links(fetch(f"/communities?page={page}"))
        new = [s for s in found if s not in slugs]
        if not new:
            break
        slugs.extend(new)
        page += 1
    # Other pages that may link communities not in the directory.
    for extra in ["/", "/about"]:
        for s in community_links(fetch(extra)):
            if s not in slugs:
                slugs.append(s)
    return slugs


def text(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse_detail(path, page_html):
    name = text(re.search(r"<h1>(.*?)</h1>", page_html, re.S).group(1))
    fields = dict(
        (text(k).lower(), v)
        for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", page_html, re.S)
    )
    addr_lines = [text(x) for x in re.split(r"<br\s*/?>", fields.get("address", ""))]
    street = addr_lines[0] if addr_lines else ""
    m = re.match(r"(.+?),\s*([A-Z]{2})\s+(\d{5})", addr_lines[-1] if addr_lines else "")
    city, state, zip_ = (m.group(1), m.group(2), m.group(3)) if m else ("", "", "")
    care = re.findall(r'<span class="badge">(.*?)</span>', fields.get("care offerings", ""))
    return {
        "slug": path.rsplit("/", 1)[-1],
        "url": SITE + path,
        "name": name,
        "street": street,
        "city": city,
        "state": state,
        "zip": zip_,
        "care_offerings": [text(c) for c in care],
        "administrator": text(fields.get("administrator", "")),
        "phone": text(fields.get("phone", "")),
    }


def scrape():
    return [parse_detail(p, fetch(p)) for p in discover_slugs()]


if __name__ == "__main__":
    locations = scrape()
    with open("data/website_locations.json", "w") as f:
        json.dump(locations, f, indent=2)
    print(f"Scraped {len(locations)} locations")
    for loc in locations:
        print(f"  {loc['name']:<45} {loc['street']:<32} {loc['city']}, {loc['state']} {loc['zip']}  {loc['care_offerings']}")
