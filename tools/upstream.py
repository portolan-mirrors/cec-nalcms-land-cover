"""Find the CEC's North American land cover editions and probe their zips.

The Commission for Environmental Cooperation (CEC) publishes each edition of
the NALCMS land cover map on its own page of the North American
Environmental Atlas. Each page links a zip of the North American GeoTIFF
(``land_cover_<year>v<version>_<res>_tif.zip``) and a zip of the PDF map and
metadata. There is no STAC, no bucket listing and no ETag. The change signals
are the set of zip links on the atlas pages and each zip's ``Content-Length``
and ``Last-Modified``, from one HEAD request.

The atlas pages are found through the site's WordPress search API, so a new
edition's page (for example a 2025 map) is found without a code change.

    python tools/upstream.py            # print the editions and their zip headers
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime

SITE = "https://www.cec.org"
ATLAS = f"{SITE}/north-american-environmental-atlas/"
SEARCH = f"{SITE}/wp-json/wp/v2/search"
# An atlas page of a land cover map. Change maps ("land-cover-change-...") and
# the 2005-2010 change at 250 m are other products, not mirrored here.
PAGE_RE = re.compile(r"^https://www\.cec\.org/north-american-environmental-atlas/"
                     r"land-cover-(?!change)[a-z0-9-]*/$")
# The North American GeoTIFF zip. The per-country zips (can_, usa_, mex_)
# hold the same map clipped to each country, so they are not mirrored.
ZIP_RE = re.compile(r'href="(?P<href>[^"]*/(?P<dir>[0-9_]+land_cover_(?P<year>\d{4})_(?P<res>\d+)m)/'
                    r'land_cover_(?P=year)v(?P<version>\d+)_(?P=res)m_tif\.zip)"')
PDF_SUFFIX = "_pdf.zip"
USER_AGENT = ("portolan-mirrors-cec-nalcms-land-cover/1.0 "
              "(+https://github.com/portolan-mirrors/cec-nalcms-land-cover)")
ATTEMPTS = 5
# The pages the mirror was built from, searched for even if the search API
# stops listing one of them.
KNOWN_PAGES = [
    f"{ATLAS}land-cover-2005-modis-250m/",
    f"{ATLAS}land-cover-2010-modis-250m/",
    f"{ATLAS}land-cover-2010-landsat-30m/",
    f"{ATLAS}land-cover-30m-2015-landsat-and-rapideye/",
    f"{ATLAS}land-cover-30m-2020/",
]


def request(url: str, method: str = "GET", headers: dict | None = None):
    """urlopen with retries on network errors and 5xx answers."""
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return urllib.request.urlopen(
                urllib.request.Request(url, method=method, headers=hdrs), timeout=60)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == ATTEMPTS:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == ATTEMPTS:
                raise
        time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def get_text(url: str) -> str:
    with request(url) as resp:
        return resp.read().decode("utf-8", "replace")


def atlas_pages() -> list[str]:
    """Every atlas page of a land cover map: the known ones, and whatever the
    site's search finds for "land cover"."""
    q = urllib.parse.urlencode({"search": "land cover", "per_page": 100})
    found = [r["url"] for r in json.loads(get_text(f"{SEARCH}?{q}"))]
    return sorted({*KNOWN_PAGES, *(u for u in found if PAGE_RE.match(u))})


def edition_id(year: int, res: int) -> str:
    return f"nalcms-{year}-{res}m"


def zip_links(page_url: str, html: str) -> list[dict]:
    """The North American GeoTIFF zips a page links, one per edition."""
    out = []
    for m in ZIP_RE.finditer(html):
        href = m.group("href")
        url = href if href.startswith("http") else SITE + href
        out.append({"id": edition_id(int(m.group("year")), int(m.group("res"))),
                    "year": int(m.group("year")), "resolution": int(m.group("res")),
                    "version": int(m.group("version")), "page": page_url, "url": url,
                    "pdf_url": url.removesuffix("_tif.zip") + PDF_SUFFIX})
    return out


def editions() -> dict[str, dict]:
    """Edition id -> its page, version and zip URLs."""
    out: dict[str, dict] = {}
    for page in atlas_pages():
        try:
            html = get_text(page)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and page in KNOWN_PAGES:
                continue  # reported by sync as an edition the site no longer links
            raise
        for e in zip_links(page, html):
            if e["id"] in out and out[e["id"]]["url"] != e["url"]:
                raise SystemExit(f"two different {e['id']} zips: {out[e['id']]['url']} "
                                 f"and {e['url']}")
            out[e["id"]] = e
    return out


def iso(http_date: str | None) -> str | None:
    if not http_date:
        return None
    return parsedate_to_datetime(http_date).strftime("%Y-%m-%dT%H:%M:%SZ")


def head(url: str) -> dict:
    """The zip's size and Last-Modified (as RFC 3339 UTC)."""
    with request(url, method="HEAD") as resp:
        size = resp.headers.get("Content-Length")
        if size is None or not size.isdigit():
            raise SystemExit(f"{url}: no Content-Length in the HEAD answer")
        return {"url": url, "size": int(size),
                "last_modified": iso(resp.headers.get("Last-Modified"))}


def probe() -> dict[str, dict]:
    """Every edition the atlas links, with its zip's HEAD headers."""
    out = {}
    for eid, e in sorted(editions().items()):
        out[eid] = {**e, **head(e["url"])}
    return out


def main() -> int:
    print(json.dumps(probe(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
