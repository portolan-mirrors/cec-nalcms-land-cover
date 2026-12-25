#!/usr/bin/env python3
"""Unit tests of the sync's change detection (no network).

* The atlas page parser finds the North American GeoTIFF zip of an edition,
  and ignores the per-country zips, the map package and the PDF zip.
* The search filter keeps land cover map pages and drops the change maps.
* plan(): an edition without a state is new, a changed version or zip size
  is a replacement, a Last-Modified change alone is a notice, an edition
  missing from the atlas is a notice, and a forced edition must exist.
* main(): due editions that do not fit on disk convert nothing and exit 3.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import sync  # noqa: E402
import upstream  # noqa: E402

D = "/files/atlas_layers/1_terrestrial_ecosystems/1_01_0_land_cover_2020_30m"
PAGE = f"""
<a href="{D}/can_land_cover_2020v2_30m_tif.zip">Canada</a>
<a href="{D}/land_cover_2020v2_30m_mappackage.zip">map package</a>
<a href="{D}/land_cover_2020v2_30m_pdf.zip">pdf</a>
<a href="{D}/land_cover_2020v2_30m_tif.zip">North America</a>
<a href="{D}/usa_land_cover_2020v2_30m_tif.zip">USA</a>
"""

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")
    else:
        print(f"ok  {name}")


links = upstream.zip_links("https://www.cec.org/p/", PAGE)
check("one North American zip", [e["id"] for e in links], ["nalcms-2020-30m"])
check("version and urls", (links[0]["version"], links[0]["url"], links[0]["pdf_url"]),
      (2, f"https://www.cec.org{D}/land_cover_2020v2_30m_tif.zip",
       f"https://www.cec.org{D}/land_cover_2020v2_30m_pdf.zip"))
A = "https://www.cec.org/north-american-environmental-atlas/"
check("land cover pages only",
      [bool(upstream.PAGE_RE.match(A + p)) for p in
       ("land-cover-30m-2025/", "land-cover-change-30m-2015-2020-landsat/",
        "land-cover-2005-modis-250m/", "precipitation-1981-2010-annual/")],
      [True, False, True, False])


def probe(size, version=2, lm="2026-09-15T00:00:00Z"):
    return {"url": "u", "size": size, "version": version, "last_modified": lm}


def state(size, version=2, lm="2026-09-15T00:00:00Z"):
    return {"version": version, "source": {"url": "u", "size": size, "last_modified": lm}}


E, F = "nalcms-2020-30m", "nalcms-2025-30m"
p = sync.plan({E: probe(10), F: probe(20)}, {E: state(10)}, [])
check("new edition", (p["new"], p["replaced"], p["due"]), ([F], [], [F]))
p = sync.plan({E: probe(11)}, {E: state(10)}, [])
check("size replaced", (p["replaced"], p["due"]), ([E], [E]))
p = sync.plan({E: probe(10, version=3)}, {E: state(10)}, [])
check("version replaced", p["due"], [E])
p = sync.plan({E: probe(10, lm="2027-01-01T00:00:00Z")}, {E: state(10)}, [])
check("date only", (p["due"], len(p["notices"])), ([], 1))
p = sync.plan({E: probe(10)}, {"nalcms-2015-30m": state(9), E: state(10)}, [])
check("dropped from atlas", (p["due"], len(p["notices"])), ([], 1))
p = sync.plan({E: probe(10)}, {E: state(10)}, [E])
check("forced", p["due"], [E])
try:
    sync.plan({E: probe(10)}, {E: state(10)}, [F])
    failures.append("forcing an edition the atlas does not link should fail")
except SystemExit:
    print("ok  forced edition must exist")
check("newest by resolution",
      sync.newest_by_resolution([E, "nalcms-2015-30m", "nalcms-2005-250m", "nalcms-2010-250m"]),
      {30: E, 250: "nalcms-2010-250m"})

# Three due 30 m editions with room for one: nothing converts, exit 3, manual.
import collections  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "github_output"
    saved = (upstream.probe, sync.load_states, sync.write_summary, shutil.disk_usage, sys.argv,
             os.environ.get("GITHUB_OUTPUT"))
    Usage = collections.namedtuple("Usage", "total used free")
    calls = []
    sys.modules["convert"] = types.SimpleNamespace(convert=lambda *a, **k: calls.append(a))
    try:
        upstream.probe = lambda: {"nalcms-2010-30m": probe(10), "nalcms-2015-30m": probe(20),
                                  E: probe(30)}
        sync.load_states = lambda: {}
        sync.write_summary = lambda summary: None
        shutil.disk_usage = lambda path: Usage(0, 0, 40e9)
        os.environ["GITHUB_OUTPUT"] = str(out)
        sys.argv = ["sync.py", "--work", f"{tmp}/w", "--data", f"{tmp}/d"]
        rc = sync.main()
        check("too little disk for three editions",
              (rc, "manual=true" in out.read_text(), calls), (sync.EXIT_MANUAL, True, []))
        check("the newest 30 m edition fits in 40 GB",
              sync.disk_shortfall(Path(tmp, "w"), Path(tmp, "d"), [E], {30: E}), None)
    finally:
        (upstream.probe, sync.load_states, sync.write_summary, shutil.disk_usage, sys.argv,
         gho) = saved
        del sys.modules["convert"]
        if gho is None:
            os.environ.pop("GITHUB_OUTPUT", None)
        else:
            os.environ["GITHUB_OUTPUT"] = gho

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("sync detection ok")
