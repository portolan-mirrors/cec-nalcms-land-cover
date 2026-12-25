"""Add the editions the CEC has published or revised since the last sync, and only those.

The change signal is cheap: one search API call and one GET per land cover
page of the CEC's atlas (which editions and versions it links), and one HEAD
per edition's zip (Content-Length, Last-Modified), compared with
``state/<edition>.json``. The CEC serves no ETag or checksum.

* An edition the atlas links and no state holds is **new** (a 2025 map, say):
  it is converted.
* An edition whose version or zip size changed is **replaced** (the CEC
  issued a revision, as it did for each 30 m edition in 2024): it is
  converted again.
* An edition whose zip has only a new Last-Modified is reported, not rebuilt:
  every zip's Last-Modified is 2026-09-15, years after the editions'
  publication dates, so a date alone is no sign of a revision.
* An edition in the state that the atlas no longer links stays in the
  catalog, with a notice.

Before converting anything the job checks the free disk for every due edition
at once. Converting a 30 m edition needs its two zips, the extracted GeoTIFF
and the COG (``NEED_GB``), and the newest 30 m edition also gets its web COG
(``WEB_GB``). If the due editions do not fit it converts nothing and exits 3,
and the workflow opens an issue asking for a manual rebuild. Then it
converts, builds the overviews (and the web COG and thumbnail when the newest
edition of a resolution changed), and rebuilds the tree. The workflow gates,
publishes and commits.

    python tools/sync.py --dry-run                   # what is due, and why
    python tools/sync.py --work /tmp/cec             # convert what is due, rebuild
    python tools/sync.py --edition nalcms-2020-30m   # rebuild one edition regardless
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upstream  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
SUMMARY = ROOT / "work" / "sync" / "summary.json"
NEED_GB = {30: 16, 250: 1}    # scratch for converting one edition
KEEP_GB = {30: 5, 250: 0.2}   # one converted edition's COG, overview and documents
WEB_GB = {30: 12, 250: 0.5}   # the web COG and its scratch grid, newest edition only
EXIT_MANUAL = 3


def load_states() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted(STATE.glob("nalcms-*.json"))}


def plan(probe: dict[str, dict], states: dict[str, dict], forced: list[str]) -> dict:
    new = sorted(e for e in probe if e not in states)
    replaced = sorted(e for e in probe if e in states and (
        probe[e]["size"] != states[e]["source"]["size"]
        or probe[e]["version"] != states[e]["version"]
        or probe[e]["url"] != states[e]["source"]["url"]))
    notices = []
    for e in sorted(probe):
        if e in states and e not in replaced and \
                probe[e]["last_modified"] != states[e]["source"]["last_modified"]:
            notices.append(f"{e}: the CEC's zip has a new Last-Modified "
                           f"({states[e]['source']['last_modified']} -> "
                           f"{probe[e]['last_modified']}) and the same size; not rebuilt")
    for e in sorted(set(states) - set(probe)):
        notices.append(f"{e}: the CEC's atlas no longer links this edition's zip; "
                       "the catalog keeps it")
    for e in forced:
        if e not in probe:
            raise SystemExit(f"--edition {e}: the CEC's atlas links no such edition")
    due = sorted(set(new) | set(replaced) | set(forced))
    return {"new": new, "replaced": replaced, "forced": sorted(forced), "due": due,
            "notices": notices}


def newest_by_resolution(ids) -> dict[int, str]:
    out: dict[int, tuple[int, str]] = {}
    for eid in ids:
        _, year, res = eid.split("-")
        r, y = int(res.removesuffix("m")), int(year)
        if r not in out or y > out[r][0]:
            out[r] = (y, eid)
    return {r: eid for r, (_, eid) in out.items()}


def set_output(**values) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a") as out:
        for k, v in values.items():
            out.write(f"{k}={v}\n")


def write_summary(summary: dict) -> None:
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=1) + "\n")


def need_gb(due: list[str], newest: dict[int, str]) -> tuple[float, float]:
    """(scratch, kept) gigabytes for the due editions."""
    res = [(e, int(e.split("-")[2].removesuffix("m"))) for e in due]
    scratch = max((NEED_GB[r] for _, r in res), default=0)
    kept = sum(KEEP_GB[r] + (WEB_GB[r] if newest.get(r) == e else 0) for e, r in res)
    return scratch, kept


def disk_shortfall(work: Path, data: Path, due: list[str], newest: dict[int, str]) -> str | None:
    """Why the due editions will not fit on disk, or None when they do."""
    data.mkdir(parents=True, exist_ok=True)
    scratch, kept = need_gb(due, newest)
    work_free = shutil.disk_usage(work).free / 1e9
    data_free = shutil.disk_usage(data).free / 1e9
    if os.stat(work).st_dev == os.stat(data).st_dev:
        if work_free < scratch + kept:
            return f"{work_free:.1f} GB free; {due} need {scratch + kept:.1f} GB"
        return None
    if work_free < scratch:
        return f"{work_free:.1f} GB free in {work}; converting needs {scratch} GB"
    if data_free < kept:
        return f"{data_free:.1f} GB free in {data}; {due} need {kept:.1f} GB"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print what is due and stop")
    ap.add_argument("--edition", action="append", default=[],
                    help="rebuild this edition even if unchanged (repeatable)")
    ap.add_argument("--work", type=Path, default=ROOT / "work" / "scratch",
                    help="scratch directory for the zips and the extracted GeoTIFF")
    ap.add_argument("--data", type=Path, default=ROOT / "work" / "data")
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 2)
    args = ap.parse_args()

    probe = upstream.probe()
    states = load_states()
    summary = plan(probe, states, args.edition)
    newest = newest_by_resolution({*probe, *states})
    for line in summary["notices"]:
        print(f"notice: {line}")
    print(f"due: {summary['due'] or 'nothing'} (new {summary['new']}, "
          f"replaced {summary['replaced']}, forced {summary['forced']})")
    write_summary(summary)
    set_output(changed=str(bool(summary["due"])).lower(), due=" ".join(summary["due"]))
    if args.dry_run or not summary["due"]:
        return 0

    args.work.mkdir(parents=True, exist_ok=True)
    short = disk_shortfall(args.work, args.data, summary["due"], newest)
    if short:
        summary["manual_rebuild"] = summary["due"]
        write_summary(summary)
        set_output(manual="true")
        print(f"too little disk: {short}. Rebuild by hand (README: How this mirror "
              "stays current).")
        return EXIT_MANUAL

    import build_catalog
    import convert
    import make_overview
    import make_thumbnail
    for eid in summary["due"]:
        state = convert.convert(eid, args.work, args.data, args.threads, keep=False)
        make_overview.build_overview(state, args.data, args.threads)
        if newest.get(state["resolution"]) == eid:
            make_overview.build_web(state, args.data, args.threads)
            coll = build_catalog.COLLECTIONS[state["resolution"]]["id"]
            make_thumbnail.render(args.data / eid / "overview.tif",
                                  build_catalog.CATALOG / coll / "thumbnail.png",
                                  state["resolution"])
        (STATE / f"{eid}.json").write_text(json.dumps(state, indent=1, ensure_ascii=False)
                                           + "\n")
    build_catalog.build(args.data)
    summary["rebuilt"] = summary["due"]
    write_summary(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
