"""Generate the whole catalog tree from the edition states.

Inputs, all small and tracked in git:

* ``state/nalcms-<year>-<res>m.json``: one per edition, written by
  tools/convert.py and tools/make_overview.py (the CEC's zips and their
  sha256, the COG's size, digests and grid, the overviews, the CEC's
  documents, and the classes with their pixel counts);
* the thumbnails from tools/make_thumbnail.py and the icon from tools/icon.py.

Outputs under ``catalog/``: the root catalog, one collection per resolution
(``land-cover-30m``, ``land-cover-250m``), one item per edition, each
collection's ``items.parquet`` (stac-geoparquet) and style, and every
README.md and AGENTS.md. With ``--data DIR`` (the directory tools/convert.py
wrote), each edition's COG, overview, web COG and CEC documents are
hard-linked into its item directory, so tools/publish.py uploads them; git
ignores them. Running it twice gives identical bytes.

    python tools/build_catalog.py --data work/data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STATE = ROOT / "state"
CATALOG_ID = "cec-nalcms-land-cover"
TITLE = "CEC North American Land Cover (NALCMS)"
PUBLIC = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover"
HOSTING = "https://source.coop/portolan-mirrors/cec-nalcms-land-cover"
REPO = "https://github.com/portolan-mirrors/cec-nalcms-land-cover"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
CONTACT = "nissim@radiant.earth"
CEC = "https://www.cec.org"
NALCMS = "https://www.cec.org/north-american-land-change-monitoring-system/"
ATLAS = "https://www.cec.org/north-american-environmental-atlas/"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
GEOBON = "https://stac.geobon.org/collections/cec_land_cover"
PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "classification": "https://stac-extensions.github.io/classification/v2.0.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
    "sci": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "item_assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
}
COG = "image/tiff; application=geotiff; profile=cloud-optimized"

# One collection per resolution: the two are different products (Landsat and
# RapidEye at 30 m, MODIS at 250 m) with the same 19-class legend.
COLLECTIONS = {
    30: {"id": "land-cover-30m", "title": "North American Land Cover, 30 m (Landsat)",
         "short": "30 m", "sensor": "Landsat (and RapidEye over Mexico in 2015)",
         "keywords": ["Landsat", "RapidEye", "30 m"]},
    250: {"id": "land-cover-250m", "title": "North American Land Cover, 250 m (MODIS)",
          "short": "250 m", "sensor": "MODIS",
          "keywords": ["MODIS", "250 m"]},
}
PROVIDERS = [
    {"name": "Commission for Environmental Cooperation (CEC)",
     "roles": ["producer", "licensor", "processor"], "url": NALCMS,
     "description": ("Compiles the national maps into one North American map for the North "
                     "American Land Change Monitoring System (NALCMS) and publishes it in its "
                     "North American Environmental Atlas.")},
    {"name": "Canada Centre for Remote Sensing (CCRS), Natural Resources Canada",
     "roles": ["producer"], "url": "https://natural-resources.canada.ca/",
     "description": "Maps Canada."},
    {"name": "U.S. Geological Survey (USGS)", "roles": ["producer"],
     "url": "https://www.usgs.gov/", "description": "Maps the United States, Alaska included."},
    {"name": "CONABIO, CONAFOR and INEGI", "roles": ["producer"],
     "url": "https://www.gob.mx/conabio",
     "description": ("Map Mexico: the Comisión Nacional para el Conocimiento y Uso de la "
                     "Biodiversidad, the Comisión Nacional Forestal and the Instituto Nacional "
                     "de Estadística y Geografía.")},
    {"name": "Portolan Mirrors", "roles": ["host"], "url": HOSTING, "email": CONTACT,
     "description": ("Converts the CEC's North American GeoTIFFs to COGs and hosts them with "
                     "the item JSON, item index, overviews and documentation.")},
]
CONTACTS = [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
             "roles": ["maintainer"], "emails": [{"value": CONTACT}]}]
LICENSE_LINKS = [
    {"rel": "license", "href": CC_BY, "type": "text/html",
     "title": "Creative Commons Attribution 4.0 International (CC BY 4.0)"},
]
KEYWORDS = ["land cover", "NALCMS", "North American Land Change Monitoring System",
            "Commission for Environmental Cooperation", "CEC", "North America", "Canada",
            "United States", "Mexico", "LCCS"]


# ---------------------------------------------------------------- helpers

def multihash(sha256_hex: str) -> str:
    return "1220" + sha256_hex


def browser(rel_json: str) -> str:
    return BROWSER + f"{PUBLIC}/{rel_json}".removeprefix("https://")


def nav_links(rel_json: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser(rel_json), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": HOSTING, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_line(rel_json: str) -> str:
    return (f"[Open in data browser]({browser(rel_json)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING})")


def doc_links(readme: str, agents: str) -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": readme},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": agents},
    ]


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def file_fields(path: Path) -> dict:
    data = path.read_bytes()
    return {"file:size": len(data), "file:checksum": multihash(hashlib.sha256(data).hexdigest())}


def fmt(n: int) -> str:
    return f"{n:,}"


def claim_sql(sql: str) -> str:
    """A claim check for the line above: a query whose rows would disprove it.
    tests/test_doc_queries.py runs it."""
    return f"<!--\n{sql}\n-->"


def slug(name: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "_" for ch in name.strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")


# ---------------------------------------------------------------- editions

class Edition:
    def __init__(self, state: dict):
        self.state = state
        self.id = state["id"]
        self.year = state["year"]
        self.res = state["resolution"]
        self.version = state["version"]
        self.coll = COLLECTIONS[self.res]
        self.dir = f"{self.coll['id']}/{self.id}"
        self.start = f"{self.year}-01-01T00:00:00Z"
        self.end = f"{self.year}-12-31T23:59:59Z"
        self.title = f"North American Land Cover {self.year}, {self.res} m (version {self.version})"

    @property
    def updated(self) -> str:
        return self.state["converted"]

    @property
    def classes(self) -> list[dict]:
        return self.state["classes"]

    @property
    def citation(self) -> str:
        """The CEC's credit line from the metadata page, with the page URL.
        The metadata page is used rather than HowToCite: the 2010 30 m
        HowToCite file names another layer ("Political Boundaries")."""
        return f"{self.state['metadata']['credits']} Available at {self.state['page']}"

    def files(self) -> list[tuple[str, dict]]:
        """(path relative to the item directory, digest record) of every hosted file."""
        s = self.state
        out = [(s["cog"]["name"], s["cog"])]
        for key in ("overview", "web"):
            if s.get(key):
                out.append((s[key]["name"], s[key]))
        out += [(f"metadata/{d['name']}", d) for d in s["docs"]]
        return out


def class_entry(c: dict, res: int) -> dict:
    return {"value": c["value"], "name": slug(c["name"]), "title": c["name"],
            "color_hint": c["rgb"],
            "description": (f"NALCMS level II class {c['value']}. Spanish: \"{c['name_es']}\"; "
                            f"French: \"{c['name_fr']}\" (the CEC's attribute table).")}


BACKGROUND = {"value": 0, "name": "no_data", "title": "No data (outside the mapped area)",
              "color_hint": "000000", "nodata": True,
              "description": ("Value 0 has no class name in the CEC's attribute table: the "
                              "ocean, Greenland and everything else outside Canada, the United "
                              "States and Mexico. The COGs declare 0 as nodata.")}


def classes_for(e: Edition) -> list[dict]:
    return [BACKGROUND, *[class_entry(c, e.res) for c in e.classes]]


def grid_bbox(grid: dict) -> list[float]:
    a, _, c, _, e, f = grid["transform"][:6]
    rows, cols = grid["shape"]
    return [round(c, 4), round(f + e * rows, 4), round(c + a * cols, 4), round(f, 4)]


def rgba_bands() -> list[dict]:
    return [{"name": "red", "description": "Red of the CEC's class colour"},
            {"name": "green", "description": "Green of the CEC's class colour"},
            {"name": "blue", "description": "Blue of the CEC's class colour"},
            {"name": "alpha", "description": "255 where the pixel has a class, 0 elsewhere"}]


DOCS = [
    # (match on the lower-case name, key, type, roles, title)
    ("_metadata.html", "metadata-html", "text/html", ["metadata"], "CEC metadata page (HTML)"),
    ("howtocite", "citation", "text/plain", ["metadata"],
     "How to cite, in English, Spanish and French (text)"),
    ("terms_of_use.doc", "terms-of-use", "application/msword", ["metadata"],
     "CEC terms of use (Word)"),
    ("class_definitions_en.doc", "class-definitions-en", "application/msword", ["metadata"],
     "NALCMS class definitions, English (Word)"),
    ("class_definitions_es.doc", "class-definitions-es", "application/msword", ["metadata"],
     "NALCMS class definitions, Spanish (Word)"),
    ("class_definitions_fr.doc", "class-definitions-fr", "application/msword", ["metadata"],
     "NALCMS class definitions, French (Word)"),
    ("class_definitions.doc", "class-definitions", "application/msword", ["metadata"],
     "NALCMS class definitions, English, Spanish and French (Word)"),
    ("legend_19class_en.qlr", "legend-qgis-en", "application/xml", ["metadata"],
     "CEC legend for QGIS, English (QLR)"),
    ("legend_19class_es.qlr", "legend-qgis-es", "application/xml", ["metadata"],
     "CEC legend for QGIS, Spanish (QLR)"),
    ("legend_19class_fr.qlr", "legend-qgis-fr", "application/xml", ["metadata"],
     "CEC legend for QGIS, French (QLR)"),
    ("legend_19class_en.lyrx", "legend-arcgis-en", "application/json", ["metadata"],
     "CEC legend for ArcGIS Pro, English (LYRX)"),
    ("legend_19class_es.lyrx", "legend-arcgis-es", "application/json", ["metadata"],
     "CEC legend for ArcGIS Pro, Spanish (LYRX)"),
    ("legend_19class_fr.lyrx", "legend-arcgis-fr", "application/json", ["metadata"],
     "CEC legend for ArcGIS Pro, French (LYRX)"),
    (".pdf", "map-pdf", "application/pdf", ["overview"], "CEC map of the edition (PDF)"),
]


def doc_asset(name: str) -> tuple[str, str, list[str], str]:
    low = name.lower()
    for match, key, typ, roles, title in DOCS:
        if low.endswith(match) or (match == "howtocite" and low.startswith(match)):
            return key, typ, roles, title
    raise SystemExit(f"unexpected document {name}")


# ---------------------------------------------------------------- items

def item_for(e: Edition, newest: bool) -> dict:
    s = e.state
    cog = s["cog"]
    w, so, ea, n = s["footprint"]
    assets = {
        "data": {
            "href": f"./{cog['name']}",
            "type": COG,
            # Also "visual": the COG carries the CEC's colour table and
            # internal overviews, so it draws in the CEC's colours at every
            # zoom, at full resolution when zoomed in.
            "roles": ["data", "visual"],
            "title": f"Land cover {e.year}, {e.res} m class codes (COG)",
            "description": (
                f"The CEC's North American {e.res} m GeoTIFF `{s['source']['member']}` "
                "converted to a cloud-optimized GeoTIFF: one uint8 band of NALCMS class codes "
                "(1-19), the CEC's legend colours embedded as a colour table, DEFLATE, 512 px "
                "blocks, internal overviews by mode resampling, nodata 0, and the CEC's "
                "Lambert azimuthal equal-area projection kept as it is. Every pixel was "
                "compared with the CEC's file after conversion."),
            "file:size": cog["size"],
            "file:checksum": multihash(cog["sha256"]),
            "data_type": "uint8",
            "nodata": 0,
            "raster:spatial_resolution": e.res,
            "raster:sampling": "area",
            "classification:classes": classes_for(e),
        },
        "overview": {
            "href": f"./{s['overview']['name']}",
            "type": COG,
            # Not "visual": portolan-browser draws an item's best-scored COG
            # (visual 8, overview 4), and the item page must draw the class
            # codes at full resolution, not this zoom-8 picture.
            "roles": ["overview"],
            "title": f"Land cover {e.year}, web overview (Web Mercator zoom 8)",
            "description": ("8-bit RGBA in the CEC's legend colours, alpha 0 outside the "
                            "mapped area, in Web Mercator at zoom 8 (about 611 m a pixel at the "
                            "equator, 390 m at 50 N). Built from the COG's mode overviews by "
                            "tools/make_overview.py. Its pixels are colours, not class codes."),
            **{"file:size": s["overview"]["size"],
               "file:checksum": multihash(s["overview"]["sha256"])},
            "proj:code": "EPSG:3857",
            "proj:shape": s["overview"]["shape"],
            "proj:bbox": grid_bbox(s["overview"]),
            "proj:transform": s["overview"]["transform"],
            "gsd": round(s["overview"]["transform"][0], 2),
            "data_type": "uint8",
            "bands": rgba_bands(),
        },
    }
    if newest and s.get("web"):
        web = s["web"]
        assets["web"] = {
            "href": f"./{web['name']}",
            "type": COG,
            "roles": ["visual"],
            "title": f"Land cover {e.year}, class codes in Web Mercator zoom {web['zoom']}",
            "description": (
                f"The class codes warped to Web Mercator at zoom {web['zoom']} by mode "
                f"resampling ({web_pixel_text(e)}), with the CEC's colour table and nodata 0. For web maps: the collection's style draws it "
                "above zoom 8. Use the `data` asset for analysis, which is the CEC's own grid "
                "with no resampling."),
            "file:size": web["size"],
            "file:checksum": multihash(web["sha256"]),
            "proj:code": "EPSG:3857",
            "proj:shape": web["shape"],
            "proj:bbox": grid_bbox(web),
            "proj:transform": web["transform"],
            "gsd": round(web["transform"][0], 2),
            "data_type": "uint8",
            "nodata": 0,
            "classification:classes": classes_for(e),
        }
    for d in s["docs"]:
        key, typ, roles, title = doc_asset(d["name"])
        origin = "PDF zip" if typ == "application/pdf" else "GeoTIFF zip"
        renamed = " (spaces in the name replaced by underscores)" if "_of_" in d["name"] else ""
        assets[key] = {"href": f"./metadata/{d['name']}", "type": typ, "roles": roles,
                       "title": title,
                       "description": f"Copied unchanged from the CEC's {origin}{renamed}.",
                       "file:size": d["size"], "file:checksum": multihash(d["sha256"])}
    props = {
        "title": e.title,
        "description": s["metadata"]["summary"],
        "datetime": None,
        "start_datetime": e.start,
        "end_datetime": e.end,
        "proj:code": None,
        "proj:wkt2": cog["wkt2"],
        "proj:shape": cog["shape"],
        "proj:transform": cog["transform"],
        "proj:bbox": cog["bbox_native"],
        "gsd": e.res,
        "nalcms:year": e.year,
        "nalcms:version": e.version,
        "nalcms:resolution": e.res,
        "nalcms:source_updated": s["source"]["last_modified"],
        "updated": e.updated,
        "sci:citation": e.citation,
    }
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA, EXT["proj"], EXT["file"], EXT["raster"],
                            EXT["classification"], EXT["sci"]],
        "id": e.id,
        "collection": e.coll["id"],
        "bbox": [w, so, ea, n],
        "geometry": {"type": "Polygon", "coordinates": [[
            [w, so], [ea, so], [ea, n], [w, n], [w, so]]]},
        "properties": props,
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json",
             "title": TITLE},
            {"rel": "parent", "href": "../collection.json", "type": "application/json",
             "title": e.coll["title"]},
            {"rel": "collection", "href": "../collection.json", "type": "application/json",
             "title": e.coll["title"]},
            *LICENSE_LINKS,
            {"rel": "via", "href": s["page"], "type": "text/html",
             "title": f"CEC atlas page of the {e.year} {e.res} m map"},
            {"rel": "via", "href": s["source"]["url"], "type": "application/zip",
             "title": (f"CEC's North American GeoTIFF zip, version {e.version} "
                       f"({s['source']['size'] / 1e9:.2f} GB; this item's source)")},
            {"rel": "alternate", "href": browser(f"{e.dir}/{e.id}.json"), "type": "text/html",
             "title": "Open in the data browser"},
        ],
        "assets": assets,
    }


# ---------------------------------------------------------------- collections

def legend_table(eds: list[Edition]) -> str:
    head = "| Code | Class | Colour | " + " | ".join(str(e.year) for e in eds) + " |"
    rows = [head, "|---:|---|---|" + "---:|" * len(eds)]
    newest = eds[-1]
    for c in newest.classes:
        shares = []
        for e in eds:
            land = e.state["pixels"] - e.state["background_pixels"]
            px = next(x["pixels"] for x in e.classes if x["value"] == c["value"])
            shares.append(f"{100 * px / land:.2f}%")
        rows.append(f"| {c['value']} | {c['name']} | `#{c['rgb']}` | " + " | ".join(shares) + " |")
    return "\n".join(rows)


def edition_table(eds: list[Edition]) -> str:
    rows = ["| Edition | Version | Source imagery | COG size | Grid (rows x columns) |",
            "|---|---:|---|---:|---|"]
    for e in eds:
        s = e.state
        rows.append(f"| [{e.year}]({browser(f'{e.dir}/{e.id}.json')}) | {e.version} | "
                    f"{imagery(e)} | {s['cog']['size'] / 1e9:.2f} GB | "
                    f"{fmt(s['cog']['shape'][0])} x {fmt(s['cog']['shape'][1])} |")
    return "\n".join(rows)


def imagery(e: Edition) -> str:
    summary = e.state["metadata"]["summary"]
    if "RapidEye" in summary:
        return "Landsat; RapidEye over Mexico"
    if "MODIS" in summary or "Moderate Resolution" in summary:
        return "MODIS"
    if "Landsat 8" in summary:
        return "Landsat 8"
    return "Landsat"


def colour_note(eds: list[Edition]) -> str:
    diffs = {e.year: e.state["source"].get("colour_table_differs") or {} for e in eds}
    changed = {y: d for y, d in diffs.items() if d}
    missing = [e.year for e in eds if not e.state["source"]["colour_table"]]
    parts = []
    if missing:
        parts.append(f"The {', '.join(map(str, missing))} GeoTIFF has no colour table of its "
                     "own" if len(missing) == 1 else
                     f"The {', '.join(map(str, missing))} GeoTIFFs have no colour table of their "
                     "own")
    legends = {e.year: {str(c["value"]): c["rgb"] for c in e.classes} for e in eds}
    for y, d in changed.items():
        legend = legends[y]
        gap = max(abs(int(rgb[i:i + 2], 16) - int(legend[v][i:i + 2], 16))
                  for v, rgb in d.items() for i in (0, 2, 4))
        levels = "one level" if gap == 1 else f"up to {gap} levels"
        parts.append(f"the {y} GeoTIFF's colour table differs from the legend by {levels} in "
                     f"{len(d)} classes")
    if not parts:
        return ("Every edition's GeoTIFF carries the same colours in its own colour table.")
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + ". The COGs carry the legend's colours."


def collection_for(res: int, eds: list[Edition]) -> dict:
    meta = COLLECTIONS[res]
    cdir = CATALOG / meta["id"]
    latest, first = eds[-1], eds[0]
    w = min(e.state["footprint"][0] for e in eds)
    s = min(e.state["footprint"][1] for e in eds)
    ea = max(e.state["footprint"][2] for e in eds)
    n = max(e.state["footprint"][3] for e in eds)
    ov = latest.state["overview"]
    desc = (
        f"The CEC's North American land cover map at {res} m, one item per edition "
        f"({', '.join(str(e.year) for e in eds)}): 19 land cover classes in one legend for "
        f"Canada, the United States and Mexico, from {meta['sensor']} imagery, produced by the "
        f"North American Land Change Monitoring System. Each item is a cloud-optimized GeoTIFF "
        "converted from the CEC's download, with the CEC's colours, a web overview and the "
        "CEC's documents. Read the [agent guide](AGENTS.md) before comparing editions.")
    assets = {
        "items": {"href": "./items.parquet", "type": "application/vnd.apache.parquet",
                  "roles": ["collection-mirror"], "title": "Item index (stac-geoparquet)",
                  "description": "Every item of this collection, one row per edition."},
        "overview": {
            "href": f"./{latest.id}/{ov['name']}", "type": COG, "roles": ["overview", "visual"],
            "title": f"Land cover {latest.year} (newest edition), web overview",
            "description": (f"The {latest.year} item's overview: every class in the CEC's "
                            "colours, 8-bit RGBA, Web Mercator zoom 8. Pixels are colours."),
            "file:size": ov["size"], "file:checksum": multihash(ov["sha256"]),
            "start_datetime": latest.start, "end_datetime": latest.end,
            "proj:code": "EPSG:3857", "proj:shape": ov["shape"], "proj:bbox": grid_bbox(ov),
            "proj:transform": ov["transform"], "gsd": round(ov["transform"][0], 2),
            "data_type": "uint8", "bands": rgba_bands(),
        },
        "style": {
            "href": "./styles/land-cover.json", "type": "application/vnd.mapbox.style+json",
            "roles": ["style", "default"],
            "title": f"Land cover {latest.year} in the CEC's colours",
            "description": ("MapLibre style (cog:// protocol) over Esri World Light Gray: the "
                            "newest edition's overview below zoom 8, its full-resolution web "
                            "COG from zoom 8."),
        },
    }
    thumb = cdir / "thumbnail.png"
    if thumb.exists():
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
            "title": "Thumbnail",
            "description": (f"{'North America' if res == 30 else 'The prairies, boreal forest and Great Lakes'} "
                            f"in {latest.year} from the overview, over Esri World Light Gray, "
                            "rendered by tools/make_thumbnail.py."),
            **file_fields(thumb)}
    style = cdir / "styles" / "land-cover.json"
    if style.exists():
        assets["style"].update(file_fields(style))
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA, EXT["item_assets"], EXT["classification"],
                            EXT["file"], EXT["proj"], EXT["raster"], EXT["sci"],
                            EXT["contacts"]],
        "id": meta["id"],
        "title": meta["title"],
        "description": desc,
        "keywords": [*KEYWORDS, *meta["keywords"]],
        "license": "CC-BY-4.0",
        "providers": PROVIDERS,
        "contacts": CONTACTS,
        "extent": {"spatial": {"bbox": [[w, s, ea, n]]},
                   "temporal": {"interval": [[first.start, latest.end]]}},
        "updated": max(e.updated for e in eds),
        "sci:citation": latest.citation,
        "summaries": {
            "nalcms:year": [e.year for e in eds],
            "nalcms:version": sorted({e.version for e in eds}),
            "gsd": [res],
        },
        "item_assets": {
            "data": {"type": COG, "roles": ["data", "visual"],
                     "title": f"Class codes, {res} m (COG)", "data_type": "uint8", "nodata": 0,
                     "raster:spatial_resolution": res,
                     "classification:classes": classes_for(latest)},
            "overview": {"type": COG, "roles": ["overview"], "title": "Web overview, zoom 8"},
            "web": {"type": COG, "roles": ["visual"], "data_type": "uint8", "nodata": 0,
                    "title": "Class codes in Web Mercator (newest edition only)",
                    "classification:classes": classes_for(latest)},
        },
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": "application/json", "title": TITLE},
            {"rel": "parent", "href": "../catalog.json", "type": "application/json",
             "title": TITLE},
            *doc_links("Collection README", "Collection agent guide"),
            *LICENSE_LINKS,
            *[{"rel": "via", "href": e.state["page"], "type": "text/html",
               "title": f"CEC atlas page, {e.year} {res} m"} for e in eds],
            {"rel": "cite-as", "href": latest.state["page"], "type": "text/html",
             "title": f"CEC atlas page of the newest edition ({latest.year})"},
            {"rel": "related", "href": NALCMS, "type": "text/html",
             "title": "North American Land Change Monitoring System (CEC)"},
            *[{"rel": "item", "href": f"./{e.id}/{e.id}.json", "type": "application/geo+json",
               "title": e.title} for e in eds],
            *nav_links(f"{meta['id']}/collection.json"),
        ],
        "assets": assets,
    }


def style_for(res: int, latest: Edition) -> dict:
    meta = COLLECTIONS[res]
    base = f"cog://{PUBLIC}/{latest.dir}"
    attribution = ("Commission for Environmental Cooperation (CEC), NALCMS, CC BY 4.0")
    sources = {
        "basemap": {"type": "raster", "tileSize": 256,
                    "attribution": "Esri, HERE, Garmin, (c) OpenStreetMap contributors",
                    "tiles": ["https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
                              "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"]},
        "overview": {"type": "raster", "tileSize": 256,
                     "url": f"{base}/{latest.state['overview']['name']}",
                     "attribution": attribution},
        "full": {"type": "raster", "tileSize": 256,
                 "url": f"{base}/{latest.state['web']['name']}", "attribution": attribution},
    }
    layers = [
        {"id": "basemap", "type": "raster", "source": "basemap"},
        {"id": "land-cover-overview", "type": "raster", "source": "overview", "maxzoom": 8,
         "paint": {"raster-resampling": "nearest"}},
        {"id": "land-cover", "type": "raster", "source": "full", "minzoom": 8,
         "paint": {"raster-resampling": "nearest"}},
    ]
    return {
        "version": 8,
        "name": f"North American Land Cover {latest.year}, {meta['short']}",
        "metadata": {"portolan:description": (
            f"The CEC's {latest.year} {res} m land cover in the CEC's legend colours over Esri "
            "World Light Gray: the zoom-8 overview below zoom 8, the full-resolution Web "
            f"Mercator COG (zoom {latest.state['web']['zoom']}) from zoom 8. Pixels outside "
            "the mapped area are transparent. Needs maplibre-cog-protocol for cog:// "
            "sources.")},
        "center": [-100, 50],
        "zoom": 2.5,
        "sources": sources,
        "layers": layers,
    }


# ---------------------------------------------------------------- docs

QUICKSTART = '''import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "{items}"
rows = duckdb.execute(f"""
    SELECT "nalcms:year", assets.data.href FROM read_parquet('{{items}}')
    ORDER BY 1
""").fetchall()

# A 40 km square centred on Monterrey, Mexico (100.31 W, 25.67 N).
with rasterio.open(rows[0][1]) as src:
    (x,), (y,) = transform("EPSG:4326", src.crs, [-100.31], [25.67])
bounds = (x - 20_000, y - 20_000, x + 20_000, y + 20_000)

for year, href in rows:
    with rasterio.open(href) as src:
        win = from_bounds(*bounds, src.transform).round_offsets().round_lengths()
        codes = src.read(1, window=win)
    urban = (codes == 17).sum() * {area} / 1e6
    print(f"{{year}}: urban and built-up {{urban:,.1f}} km2 of {{codes.size * {area} / 1e6:,.0f}} km2")
'''


def quickstart(res: int) -> str:
    meta = COLLECTIONS[res]
    return QUICKSTART.format(items=f"{PUBLIC}/{meta['id']}/items.parquet", area=res * res)


def collection_readme(res: int, eds: list[Edition], story: dict | None) -> str:
    meta = COLLECTIONS[res]
    latest, first = eds[-1], eds[0]
    items = f"{PUBLIC}/{meta['id']}/items.parquet"
    other = COLLECTIONS[30 if res == 250 else 250]
    out = [
        f"# {meta['title']}",
        "",
        nav_line(f"{meta['id']}/collection.json"),
        "",
        f"The Commission for Environmental Cooperation (CEC) and its partners in the "
        f"[North American Land Change Monitoring System]({NALCMS}) (NALCMS) map land cover across "
        "Canada, the United States and Mexico in one legend of 19 classes. Each country maps "
        "itself (Canada's CCRS; the USGS; Mexico's CONABIO, CONAFOR and INEGI) and the CEC "
        "merges the national maps into one continental map. In the CEC's words: "
        f"\"{latest.state['metadata']['summary']}\"",
        "",
        f"This collection holds the {NUMBER_WORDS.get(len(eds), len(eds))} {res} m editions, "
        f"{first.year} to {latest.year}, "
        "each a single North American cloud-optimized GeoTIFF converted from the CEC's atlas "
        f"download. The {other['short']} editions are the sibling collection "
        f"[{other['title']}]({browser(f'{other['id']}/collection.json')}). The agent guide is "
        "[AGENTS.md](AGENTS.md).",
        "",
        claim_sql(f"""SELECT "nalcms:year" FROM read_parquet('{items}')
WHERE "nalcms:year" NOT IN ({', '.join(str(e.year) for e in eds)})
UNION ALL
SELECT "nalcms:year" FROM read_parquet('{items}') GROUP BY 1 HAVING count(*) > 1
UNION ALL
SELECT 0 FROM (SELECT count(*) AS n FROM read_parquet('{items}')) WHERE n <> {len(eds)}"""),
        "",
        "## What is in each item",
        "",
        "| Asset | What it is |",
        "|---|---|",
        f"| `data` | The class codes: one uint8 band, the CEC's colour table embedded, nodata 0, {res} m, in the CEC's Lambert azimuthal equal-area projection |",
        "| `overview` | A Web Mercator RGBA picture at zoom 8 for maps |",
        f"| `web` | The newest edition only: the class codes in Web Mercator at zoom {latest.state['web']['zoom']} ({web_pixel_text(latest)}), which the style draws above zoom 8 |",
        "| `metadata-html`, `citation`, `terms-of-use`, `class-definitions*`, `legend-qgis-*`, `legend-arcgis-*`, `map-pdf` | The CEC's documents from the edition's zips, copied unchanged |",
        "",
        edition_table(eds),
        "",
        "Every edition has the same grid (" + grid_text(eds) + ") in the same projection, so a "
        "pixel of one edition lines up with the same pixel of every other.",
        "",
        claim_sql(f"""SELECT id FROM read_parquet('{items}')
WHERE "proj:transform"[1] <> {res} OR "proj:transform"[5] <> -{res}
   OR round("proj:transform"[3]) <> {round(first.state['cog']['transform'][2])}
   OR round("proj:transform"[6]) <> {round(first.state['cog']['transform'][5])}"""),
        "",
        "## Quickstart",
        "",
        "Measure the urban and built-up land (class 17) in a 40 km square around Monterrey, "
        "Mexico, in every edition. DuckDB reads the item index; rasterio reads only the "
        "square's window of each COG.",
        "",
        "```python",
        quickstart(res).rstrip(),
        "```",
        "",
    ]
    if story:
        out += [f"It printed, on {story['date']}:", "", "```text", story["output"].rstrip(), "```",
                "", change_caveat(res) + " See Accuracy and limitations.", ""]
    out += [
        "## Classes",
        "",
        "The 19 classes are the NALCMS level II classes, defined with the FAO Land Cover "
        "Classification System. Names and colours are the CEC's English legend "
        "(`legend-qgis-en`); each item's `classification:classes` also gives the Spanish and "
        "French names from the CEC's attribute table. " + colour_note(eds) + " Shares are of "
        "the classified pixels of each edition.",
        "",
        legend_table(eds),
        "",
        "Value 0 is outside the mapped area (ocean, Greenland and the rest of the world) and is "
        "the nodata value of every COG. The CEC's GeoTIFFs declare another nodata value, which "
        "no pixel holds (" + "; ".join(f"{e.year}: {fmt_nodata(e)}" for e in eds) + "); the "
        "COGs declare 0 instead. Pixel values are unchanged.",
        "",
        "## Accuracy and limitations",
        "",
        "- Each country used its own classification method, imagery and ancillary data, and the "
        "CEC merged " + ("four map sections (Alaska, Canada, the conterminous United States and "
                         "Mexico)" if res == 30 else "the three national maps") + ". Formal "
        "accuracy assessments exist for some sections only; the metadata page (`metadata-html`) "
        "gives each section's.",
        "- An edition's year is nominal. "
        + " ".join(year_note(e) for e in eds),
        "- Editions are revised: CEC replaced earlier versions with the ones here (see the "
        "version column)." + (" The CEC's own 30 m change maps (2010-2015, 2015-2020) are "
                              "separate products, not mirrored here." if res == 30 else ""),
        "- Hawaii is not in the North American files" + (
            " (the CEC's 250 m zips carry a separate Hawaii GeoTIFF, not mirrored)." if res == 250
            else ".") + " Greenland, Caribbean islands and Central America south of Mexico are "
        "outside the map.",
        "- The CEC's metadata gives the scale: \"Intended for continental-scale reference.\" "
        "It lists these applications: \"Land cover review and continental- to national-scale "
        "mapping\"; \"Environmental monitoring and change detection over time\"; \"Spatial "
        "analysis and integration with other thematic layers in the North American "
        "Environmental Atlas\"; \"Supporting cross-border environmental cooperation and "
        "policy-making among North American nations\".",
        "",
        "## Provenance",
        "",
        "Each edition's zips come from its page in the CEC's [North American Environmental "
        f"Atlas]({ATLAS}). tools/convert.py extracts the North American GeoTIFF, writes the COG "
        "(`gdal_translate -of COG`: uint8, the CEC's legend colours, DEFLATE, 512 px blocks, mode "
        "overviews, nodata 0, the CEC's projection), then reads both files block by block and "
        "stops on any differing pixel. It also checks the pixel count of every class against the "
        "CEC's attribute table. The sha256 of every hosted file is in its `file:checksum`; each "
        "item links its source zip (`via`). The [source repository](" + REPO + ") holds the "
        "tools and documents the weekly check for new editions.",
        "",
        f"GEO BON's STAC API lists a copy of the 2020 30 m map ([cec_land_cover]({GEOBON})). It "
        "is not used here: its host sends no CORS headers, so a browser cannot read it, and it "
        "has no other editions.",
        "",
        "## License and citation",
        "",
        f"[CC BY 4.0]({CC_BY}). The CEC's terms of use (`terms-of-use`), for data the CEC "
        "authors: \"This material is licensed under CC BY 4.0 (...), allowing non-exclusive rights to "
        "distribute, remix, adapt, and build upon the material in any medium or format, "
        "including for commercial purposes, so long as attribution is given to the creator.\" "
        "GEO BON's STAC lists the same map as CC-0; the CEC's own terms apply.",
        "",
        "Cite each edition as its item's `sci:citation` gives it, from the credits on the CEC's "
        "metadata page. The newest edition:",
        "",
        f"> {latest.citation}",
    ]
    return "\n".join(out)


NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
                8: "eight", 9: "nine"}


def fmt_nodata(e: Edition) -> str:
    v = e.state["source"]["nodata"]
    return f"{int(v)}" if v is not None else "nothing"


def grid_text(eds: list[Edition]) -> str:
    shapes = {tuple(e.state["cog"]["shape"]) for e in eds}
    if len(shapes) != 1:
        raise SystemExit(f"editions of one resolution have different grids: {shapes}")
    rows, cols = shapes.pop()
    return f"{fmt(rows)} rows by {fmt(cols)} columns"


YEAR_NOTES = {
    "nalcms-2010-30m": "2010 30 m, in the CEC's words: \"Canada selected most images from 2010, "
                       "with a few from 2009 and 2011; the United States primarily used 2011 "
                       "imagery; and Mexico used all available images from 2010.\"",
    "nalcms-2015-30m": "2015: \"Canada relied mainly on 2015 imagery with some scenes from 2014 "
                       "and 2016; the United States used mainly 2016 imagery with some scenes "
                       "from 2015 and 2017; and Mexico used all available RapidEye imagery "
                       "collected between January and December 2015.\"",
    "nalcms-2020-30m": "2020 (version 2): \"This 30-meter dataset reflects land cover "
                       "information for 2020 from Mexico and Canada, and 2021 over the "
                       "conterminous United States and Alaska.\" Version 1 had 2019 for the "
                       "conterminous United States.",
    "nalcms-2005-250m": "The 2005 250 m map uses 2005 MODIS imagery.",
    "nalcms-2010-250m": "2010 250 m: \"The 2010 data show a change in classification for "
                        "approximately 1 percent of the land surface\" (relative to 2005).",
}


def year_note(e: Edition) -> str:
    return YEAR_NOTES.get(e.id, f"See the {e.year} metadata page for the imagery years.")


def web_pixel_text(e: Edition) -> str:
    """How a web COG pixel compares on the ground with the edition's pixels."""
    size = e.state["web"]["transform"][0]
    south = e.state["footprint"][1]
    at_south = size * math.cos(math.radians(south))
    if at_south <= e.res:
        return (f"{at_south:.0f} m on the ground at the map's southern edge and finer to the "
                f"north, so finer than the {e.res} m pixels everywhere")
    equal = math.degrees(math.acos(e.res / size))
    return (f"{at_south:.0f} m on the ground at the map's southern edge, {e.res} m at "
            f"{equal:.0f} N and finer to the north")


def change_caveat(res: int) -> str:
    """What a difference between two editions of the collection means."""
    if res == 30:
        return ("Differences between editions mix real change with changes of method and input "
                "imagery: each country mapped each edition with its own inputs, and the CEC "
                "revised them between versions.")
    return ("The CEC made the 2010 map by updating the 2005 one where each country detected "
            "change: \"This 2010 data set was produced by updating the 2005 data to show land "
            "cover changes as determined from more recent data.\" A difference between the "
            "editions is that mapped change, with each country's own method and error: for "
            "Mexico's change mask the CEC reports \"the overall accuracy was 80 percent, with a "
            "commission error rate of 20 percent and a omission error rate of 50 percent\".")


TRANSITIONS = '''import json
import urllib.request

import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "{base}/items.parquet"
collection = "{base}/collection.json"
names = {{c["value"]: c["title"] for c in json.load(urllib.request.urlopen(
    collection))["item_assets"]["data"]["classification:classes"]}}
(first, a), *_, (last, b) = duckdb.execute(f"""
    SELECT "nalcms:year", assets.data.href FROM read_parquet('{{items}}')
    ORDER BY 1
""").fetchall()

# A 40 km square on the edge of Calgary, Canada (114.0 W, 51.1 N).
with rasterio.open(a) as src:
    (x,), (y,) = transform("EPSG:4326", src.crs, [-114.0], [51.1])
    win = from_bounds(x - 20_000, y - 20_000, x + 20_000, y + 20_000,
                      src.transform).round_offsets().round_lengths()
    before = src.read(1, window=win).astype(np.int32)
with rasterio.open(b) as src:
    after = src.read(1, window=win).astype(np.int32)

pairs, counts = np.unique(before * 100 + after, return_counts=True)
changed = [(n, p) for p, n in zip(pairs, counts) if p // 100 != p % 100 and p // 100 and p % 100]
for n, p in sorted(changed, reverse=True)[:5]:
    print(f"{{names[p // 100]}} -> {{names[p % 100]}}: {{n * {area} / 1e6:,.1f}} km2 "
          f"({{first}} to {{last}})")
'''


def collection_agents(res: int, eds: list[Edition]) -> str:
    meta = COLLECTIONS[res]
    items = f"{PUBLIC}/{meta['id']}/items.parquet"
    other = COLLECTIONS[30 if res == 250 else 250]
    crs = ("on the WGS 84 ellipsoid" if res == 30 else "on a sphere of radius 6,370,997 m "
           "(not the 30 m maps' ellipsoid, so the two grids do not align)")
    out = [
        f"# {meta['title']}: agent guide",
        "",
        f"Editions {', '.join(str(e.year) for e in eds)}, one item each, whose `data` asset is "
        f"one North American COG of class codes at {res} m. Rules that hold for both "
        "collections are in the [catalog guide](../AGENTS.md); the class table and the CEC's "
        "caveats are in the [README](README.md), whose quickstart measures one class in a window "
        "across editions.",
        "",
        "```sql",
        "SELECT id, \"nalcms:year\" AS year, \"nalcms:version\" AS version,",
        "       assets.data.href AS cog, assets.data.\"file:size\" AS bytes",
        f"FROM read_parquet('{items}')",
        "ORDER BY year;",
        "```",
        "",
        "## This collection's grid",
        "",
        f"- Lambert azimuthal equal-area, centre 45 N 100 W, {crs}. No EPSG code: use the "
        f"item's `proj:wkt2`. Each pixel is {res * res:,} m2.",
        f"- {grid_text(eds).capitalize()}, shared by every edition here.",
        ("- Window every read: an edition is too large to load whole. The internal overviews "
         "are mode-resampled class codes, so a decimated read (`out_shape=`) keeps codes valid."
         if res == 30 else
         "- An edition is small enough to read whole (`file:size`)."),
        f"- Sibling: [{other['title']}](../{other['id']}/AGENTS.md), "
        f"`{PUBLIC}/{other['id']}/items.parquet`. Do not compare its pixels with these in one "
        "change analysis.",
        "",
        "## Recipe: the largest class transitions between the first and last edition",
        "",
        "```python",
        TRANSITIONS.format(base=f"{PUBLIC}/{meta['id']}", area=res * res).rstrip(),
        "```",
        "",
        change_caveat(res) + " The README's Accuracy and limitations has more.",
    ]
    return "\n".join(out)


def root_catalog(colls: dict[int, list[Edition]]) -> dict:
    alleds = [e for eds in colls.values() for e in eds]
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA],
        "id": CATALOG_ID,
        "title": TITLE,
        "description": (
            "A Portolan mirror of the Commission for Environmental Cooperation's North American "
            "land cover maps (NALCMS): one legend of 19 classes for Canada, the United States "
            "and Mexico, at 30 m (" + ", ".join(str(e.year) for e in colls[30]) + ") and 250 m ("
            + ", ".join(str(e.year) for e in colls[250]) + "), as cloud-optimized GeoTIFFs in "
            "the CEC's colours. Read the [agent guide](AGENTS.md) before you query."),
        "updated": max(e.updated for e in alleds),
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json", "title": TITLE},
            {"rel": "self", "href": f"{PUBLIC}/catalog.json", "type": "application/json"},
            *doc_links("Catalog README", "Catalog agent guide"),
            {"rel": "icon", "href": "./_assets/icon.png", "type": "image/png",
             "title": "Catalog icon: four NALCMS class colours, not a CEC logo"},
            *[{"rel": "child", "href": f"./{COLLECTIONS[r]['id']}/collection.json",
               "type": "application/json", "title": COLLECTIONS[r]["title"]} for r in colls],
            *LICENSE_LINKS,
            *nav_links("catalog.json"),
        ],
    }


def root_readme(colls: dict[int, list[Edition]]) -> str:
    rows = []
    for r, eds in colls.items():
        m = COLLECTIONS[r]
        rows.append(f"| [{m['title']}]({browser(f'{m['id']}/collection.json')}) | "
                    f"{len(eds)} editions: {', '.join(str(e.year) for e in eds)} | "
                    f"[README]({m['id']}/README.md) · [AGENTS]({m['id']}/AGENTS.md) |")
    return "\n".join([
        f"# {TITLE}",
        "",
        nav_line("catalog.json"),
        "",
        "NALCMS is a land cover map of Canada, the United States and Mexico made jointly by the "
        "three countries in one shared 19-class legend. The national mapping agencies (Canada's CCRS, the USGS, and Mexico's "
        "CONABIO, CONAFOR and INEGI) each map their country, and the Commission for "
        f"Environmental Cooperation (CEC) merges the maps and publishes them in its [North "
        f"American Environmental Atlas]({ATLAS}). The CEC offers each edition as a zip. This "
        "catalog holds every North American edition as a cloud-optimized GeoTIFF that GDAL, "
        "rasterio or a browser can read by range.",
        "",
        "| Collection | Contents | Docs |",
        "|---|---|---|",
        *rows,
        "",
        "No 30 m map exists for 2005: the CEC's 2005 map is the 250 m MODIS one, in the second "
        "collection with its 2010 sibling.",
        "",
        f"License: [CC BY 4.0]({CC_BY}), per the CEC's terms of use. Each item's `sci:citation` "
        "gives the CEC's credit line. The collection READMEs have the class table, accuracy "
        "notes and provenance; the agent guide is [AGENTS.md](AGENTS.md).",
        "",
        f"The mirror is maintained in [{REPO.removeprefix('https://github.com/')}]({REPO}), "
        "which checks the CEC's atlas every week for new editions and versions. Contact: "
        f"{CONTACT}.",
    ])


def root_agents(colls: dict[int, list[Edition]]) -> str:
    return "\n".join([
        f"# {TITLE}: agent guide",
        "",
        "Two collections of the same 19-class legend: "
        "[land-cover-30m](land-cover-30m/AGENTS.md) (Landsat) and "
        "[land-cover-250m](land-cover-250m/AGENTS.md) (MODIS). Each has an item index, "
        f"`{PUBLIC}/<collection>/items.parquet` (stac-geoparquet, one row per edition).",
        "",
        "- Raster, not vector: join by location. Reproject your geometry to the raster's "
        "Lambert azimuthal equal-area CRS (`proj:wkt2`) rather than the raster to lon/lat: "
        "warping a class map resamples it.",
        "- Values are uint8 class codes 1-19, the same in every edition and both resolutions; "
        "0 is outside the map and is nodata. The dictionary is "
        "`item_assets.data.classification:classes` in each collection.json.",
        "- Within a collection every edition shares one grid, so one window reads the same "
        "pixels in each edition.",
        "- `overview` and `web` assets are Web Mercator pictures and resampled codes for maps. "
        "Count pixels only in `data`.",
        "- Do not mix resolutions in one change analysis: the 30 m and 250 m maps come from "
        "different sensors and methods.",
        "- Hrefs in `items.parquet` are absolute HTTPS URLs on data.source.coop; those in the "
        "item and collection JSON are relative to the file. data.source.coop serves byte "
        "ranges and CORS, and no credentials are needed.",
        "- Cite each edition with its `sci:citation`.",
        "- Freshness: each item links its CEC zip (`via`) and records its `Last-Modified` "
        f"(`nalcms:source_updated`); a weekly job checks for new editions ([repository]({REPO})).",
    ])


# ---------------------------------------------------------------- build

def load_editions() -> dict[int, list[Edition]]:
    eds = [Edition(json.loads(p.read_text())) for p in sorted(STATE.glob("nalcms-*.json"))]
    if not eds:
        raise SystemExit("no state/nalcms-*.json: run tools/convert.py first")
    for e in eds:
        if not e.state.get("overview") or not e.state.get("footprint"):
            raise SystemExit(f"{e.id}: no overview in its state; run tools/make_overview.py")
    out: dict[int, list[Edition]] = {}
    for res in COLLECTIONS:
        group = sorted((e for e in eds if e.res == res), key=lambda e: e.year)
        if group:
            if not group[-1].state.get("web"):
                raise SystemExit(f"{group[-1].id}: the newest {res} m edition has no web COG; "
                                 "run tools/make_overview.py --web")
            out[res] = group
    names = {}
    for e in eds:
        for c in e.classes:
            names.setdefault(c["value"], set()).add(c["name"])
    changed = {v: n for v, n in names.items() if len(n) > 1}
    if changed:
        raise SystemExit(f"class names differ between editions; review: {changed}")
    return out


def link_data(eds: list[Edition], data: Path) -> None:
    """Hard-link (or copy) each edition's hosted files into its item directory,
    after checking their size against the state."""
    for e in eds:
        for rel, rec in e.files():
            src = data / e.id / rel
            dst = CATALOG / e.dir / rel
            if not src.exists():
                continue
            if src.stat().st_size != rec["size"]:
                raise SystemExit(f"{src} is {src.stat().st_size} bytes, the state says "
                                 f"{rec['size']}")
            if dst.exists() and os.path.samefile(src, dst):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.unlink(missing_ok=True)
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)


def write_items_parquet(items: list[tuple[dict, str]], out: Path) -> None:
    import rustac

    absolute = []
    for item, rel_dir in items:
        item = json.loads(json.dumps(item))
        base = f"{PUBLIC}/{rel_dir}/"
        for obj in [*item["assets"].values(), *item["links"]]:
            obj["href"] = urljoin(base, obj["href"])
        absolute.append(item)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "items.parquet"
        rustac.write_sync(str(path), absolute)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out)


def build(data: Path | None) -> dict[int, list[Edition]]:
    colls = load_editions()
    stories = {}
    story_path = ROOT / "tools" / "quickstart_output.json"
    if story_path.exists():
        stories = json.loads(story_path.read_text())
    for res, eds in colls.items():
        meta = COLLECTIONS[res]
        cdir = CATALOG / meta["id"]
        if data:
            link_data(eds, data)
        dump(cdir / "styles" / "land-cover.json", style_for(res, eds[-1]))
        items = []
        for e in eds:
            item = item_for(e, newest=e is eds[-1])
            dump(CATALOG / e.dir / f"{e.id}.json", item)
            items.append((item, e.dir))
        write_items_parquet(items, cdir / "items.parquet")
        coll = collection_for(res, eds)
        coll["assets"]["items"].update(file_fields(cdir / "items.parquet"))
        dump(cdir / "collection.json", coll)
        write_text(cdir / "README.md", collection_readme(res, eds, stories.get(meta["id"])))
        write_text(cdir / "AGENTS.md", collection_agents(res, eds))
    dump(CATALOG / "catalog.json", root_catalog(colls))
    write_text(CATALOG / "README.md", root_readme(colls))
    write_text(CATALOG / "AGENTS.md", root_agents(colls))
    return colls


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, default=None,
                    help="directory tools/convert.py wrote (<edition>/...); its files are "
                         "linked into the tree for publishing")
    args = ap.parse_args()
    colls = build(args.data)
    for res, eds in colls.items():
        print(f"{COLLECTIONS[res]['id']}: {len(eds)} items, {', '.join(e.id for e in eds)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
