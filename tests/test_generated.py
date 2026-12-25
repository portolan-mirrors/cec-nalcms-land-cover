#!/usr/bin/env python3
"""The generated tree is complete and agrees with the edition states.

* Every collection that has items has an ``items.parquet`` (stac-geoparquet,
  with ``stac_version``, ``assets``, ``bbox`` and ``geometry``) registered as
  a ``collection-mirror`` asset, one row per item, every href absolute. A
  single-file collection (a collection-level data asset and no items, per
  PORTO-CORE-017 and rashid PTL-COL-001) is exempt.
* The ids of the states, the item files, the collection item links and the
  parquet rows are the same set, with no duplicates.
* Each item's data checksum is its state's sha256, its class list is the
  CEC's 19 classes plus the nodata value 0, in that edition's colours.
* Rebuilding the tree from the states changes no tracked file (the generator,
  not a hand edit, wrote it).

Run after tools/build_catalog.py.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STATE = ROOT / "state"
REQUIRED = {"id", "stac_version", "assets", "bbox", "geometry", "collection"}

failures = []
root = json.loads((CATALOG / "catalog.json").read_text())
children = [link["href"] for link in root["links"] if link["rel"] == "child"]
if not children:
    failures.append("the root catalog has no child collection")
all_states = {p.stem: json.loads(p.read_text()) for p in sorted(STATE.glob("nalcms-*.json"))}
for href in children:
    cpath = (CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    states = {k: v for k, v in all_states.items() if k.endswith(cid.removeprefix("land-cover"))}
    item_files = sorted(p for p in cdir.rglob("*.json")
                        if p.stem == p.parent.name and p.parent != cdir)
    has_data_asset = any("data" in a.get("roles", []) for a in coll.get("assets", {}).values())
    if not item_files and has_data_asset:
        print(f"ok  {cid}: single-file collection, no items.parquet needed")
        continue
    parquet = cdir / "items.parquet"
    if not parquet.exists():
        failures.append(f"{cid}: items.parquet is missing")
        continue
    if coll["assets"].get("items", {}).get("roles") != ["collection-mirror"]:
        failures.append(f"{cid}: no collection-mirror asset for items.parquet")
    table = pq.read_table(parquet)
    missing = REQUIRED - set(table.column_names)
    if missing:
        failures.append(f"{cid}: items.parquet lacks {sorted(missing)}")
    linked = [(cdir / link["href"]).resolve().stem for link in coll["links"]
              if link["rel"] == "item"]
    rows = table.column("id").to_pylist()
    sets = {"states": list(states), "item files": [p.stem for p in item_files],
            "item links": linked, "parquet rows": rows}
    for name, ids in sets.items():
        if len(ids) != len(set(ids)):
            failures.append(f"{cid}: duplicate ids among the {name}")
        if set(ids) != set(states):
            failures.append(f"{cid}: the {name} differ from the states: "
                            f"missing {sorted(set(states) - set(ids))}, "
                            f"unexpected {sorted(set(ids) - set(states))}")
    for path in item_files:
        item = json.loads(path.read_text())
        state = states.get(item["id"])
        if state is None:
            continue
        data = item["assets"]["data"]
        if data.get("file:checksum") != "1220" + state["cog"]["sha256"]:
            failures.append(f"{item['id']}: data checksum is not the state's sha256")
        got = [(c["value"], c["color_hint"]) for c in data.get("classification:classes", [])]
        want = [(0, "000000")] + [(c["value"], c["rgb"]) for c in state["classes"]]
        if got != want or [c["value"] for c in state["classes"]] != list(range(1, 20)):
            failures.append(f"{item['id']}: classes differ from the CEC legend in the state")
        nodata = [c["value"] for c in data["classification:classes"] if c.get("nodata")]
        if data.get("nodata") != 0 or nodata != [0]:
            failures.append(f"{item['id']}: nodata is not 0")
        if "visual" in item["assets"]["overview"]["roles"]:
            failures.append(f"{item['id']}: the item overview must not be visual")
    for col in ("assets", "links"):
        for value in table.column(col).to_pylist():
            hrefs = [a["href"] for a in (value.values() if col == "assets" else value) if a]
            if any("://" not in h for h in hrefs):
                failures.append(f"{cid}: items.parquet holds a relative {col} href")
                break
    print(f"ok  {cid}: {len(rows)} items")

# The tree is the generator's output: a rebuild from state/ changes no byte of
# any JSON or Markdown file under catalog/.
def snapshot() -> dict:
    return {p: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(CATALOG.rglob("*")) if p.suffix in (".json", ".md")}


before = snapshot()
proc = subprocess.run([sys.executable, str(ROOT / "tools" / "build_catalog.py")], cwd=ROOT,
                      capture_output=True, text=True)
if proc.returncode != 0:
    failures.append(f"build_catalog.py failed: {proc.stderr.strip()[-300:]}")
after = snapshot()
changed = sorted(str(p.relative_to(ROOT)) for p in set(before) | set(after)
                 if before.get(p) != after.get(p))
if changed:
    failures.append("rebuilding from state/ changed: " + ", ".join(changed[:10]))

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("generated tree complete")
