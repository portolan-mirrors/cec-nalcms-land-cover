"""Convert one NALCMS land cover edition from the CEC's zip into a COG, and record it.

Steps, for one edition (``nalcms-<year>-<res>m``):

1. Download the edition's North American GeoTIFF zip and its PDF zip from the
   CEC atlas (skipped when a local copy has the size the HEAD reports).
2. Extract the North American GeoTIFF, its ESRI attribute table
   (``.tif.vat.dbf``: class names in English, Spanish and French, and pixel
   counts) and the CEC's documents: the metadata page, the citation file, the
   terms of use, the class definitions and the legend files, and the PDF map.
   The ``.tif.ovr`` pyramids are not extracted: the COG builds its own. The
   Hawaii GeoTIFF in the 250 m zips is not mirrored.
3. Read the class colours from the CEC's English QGIS legend
   (``*_legend_19class_en.qlr``) and check that the GeoTIFF's own colour
   table, where it has one, holds the same colours.
4. Check the grid: north up, square pixels of the edition's resolution, one
   band, projected in metres.
5. Write the COG with ``gdal_translate -of COG``: one uint8 band of CEC class
   codes with the CEC's colour table embedded, DEFLATE, 512 px blocks,
   mode-resampled internal overviews, nodata 0 (the CEC's unclassified
   background, outside the three countries), the CEC's CRS kept as it is, and
   band statistics recomputed with ``-stats`` and embedded.
6. Compare every pixel of the COG with the source, block by block, counting
   the pixels of each class on the way. Any difference stops the run, and so
   do counts that differ from the CEC's attribute table.
7. Hash the outputs and write ``state/<edition>.json``, which is all that
   tools/build_catalog.py needs to describe the edition.

    python tools/convert.py nalcms-2020-30m --work /scratch/cec --out work/data

Peak disk use for a 30 m edition is the zip, the extracted GeoTIFF and the
COG (about 11 GB).
"""
from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upstream  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
NODATA = 0
CLASSES = range(1, 20)          # the 19 NALCMS level II classes
COG_OPTIONS = ["COMPRESS=DEFLATE", "LEVEL=6", "PREDICTOR=NO", "BLOCKSIZE=512",
               "BIGTIFF=IF_SAFER", "OVERVIEWS=IGNORE_EXISTING", "OVERVIEW_RESAMPLING=MODE",
               "STATISTICS=YES"]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def digests(path: Path) -> dict:
    sha, md5 = hashlib.sha256(), hashlib.md5()  # noqa: S324 - ETag check, not security
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            sha.update(chunk)
            md5.update(chunk)
    return {"size": path.stat().st_size, "sha256": sha.hexdigest(), "md5": md5.hexdigest()}


def download(url: str, size: int, dest: Path, attempts: int = 4) -> Path:
    """The zip, at the announced size. The whole transfer is retried."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size == size:
        print(f"{dest.name}: already here ({size:,} bytes)", flush=True)
        return dest
    part = dest.with_suffix(".part")
    for attempt in range(1, attempts + 1):
        t0 = time.time()
        try:
            with upstream.request(url) as resp, part.open("wb") as out:
                shutil.copyfileobj(resp, out, 1 << 22)
            got = part.stat().st_size
            if got != size:
                raise OSError(f"downloaded {got:,} bytes, the CEC announced {size:,}")
        except (OSError, http.client.HTTPException) as exc:
            part.unlink(missing_ok=True)
            if attempt == attempts:
                raise SystemExit(f"{dest.name}: download failed {attempts} times: {exc}") from None
            wait = 60 * attempt
            print(f"{dest.name}: attempt {attempt} failed ({exc}); retrying in {wait} s", flush=True)
            time.sleep(wait)
            continue
        part.rename(dest)
        print(f"{dest.name}: downloaded {size:,} bytes in {time.time() - t0:.0f} s", flush=True)
        return dest
    raise AssertionError("unreachable")


def crc32(path: Path) -> int:
    crc = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            crc = zlib.crc32(chunk, crc)
    return crc


def stem(e: dict) -> str:
    """NA_NALCMS_landcover_2020v2_30m: the CEC's name of the edition's GeoTIFF."""
    return f"NA_NALCMS_landcover_{e['year']}v{e['version']}_{e['resolution']}m"


def wanted(e: dict, name: str) -> str | None:
    """The role of a zip member this mirror keeps, or None. Members of the
    Hawaii folder (250 m zips) are skipped."""
    parts = name.split("/")
    base = parts[-1]
    if "Hawaii" in name or name.endswith("/"):
        return None
    if base == f"{stem(e)}.tif":
        return "tif"
    if base == f"{stem(e)}.tif.vat.dbf":
        return "vat"
    low = base.lower()
    if low.startswith("howtocite") and low.endswith(".txt"):
        return "doc"
    if low.startswith("na_landcover_") and low.endswith("_metadata.html"):
        return "doc"
    if low == "terms of use.doc":
        return "doc"
    if "class definitions" in low.replace("_", " ") and low.endswith(".doc"):
        return "doc"
    if "_legend_19class_" in low and low.endswith((".qlr", ".lyrx")):
        return "doc"
    return None


def doc_name(base: str) -> str:
    """Published name of a CEC document: spaces become underscores, so that
    every href is a plain URL path."""
    return base.replace(" ", "_")


def extract(e: dict, zpath: Path, dest: Path) -> tuple[Path, Path, list[Path]]:
    """The GeoTIFF, its .vat.dbf and the CEC's documents, extracted to dest."""
    dest.mkdir(parents=True, exist_ok=True)
    tif = vat = None
    docs = []
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            role = wanted(e, info.filename)
            if role is None:
                continue
            base = info.filename.split("/")[-1]
            target = dest / (doc_name(base) if role == "doc" else base)
            if not (target.exists() and target.stat().st_size == info.file_size
                    and crc32(target) == info.CRC):
                with z.open(info) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out, 1 << 22)
            if role == "tif":
                tif = target
            elif role == "vat":
                vat = target
            else:
                docs.append(target)
    if tif is None or vat is None:
        raise SystemExit(f"{zpath.name} has no {stem(e)}.tif with its .vat.dbf")
    return tif, vat, sorted(docs)


def extract_pdf(e: dict, zpath: Path, dest: Path) -> Path:
    """The PDF map from the edition's PDF zip."""
    want = f"na_landcover_{e['year']}v{e['version']}_{e['resolution']}m.pdf"
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            base = info.filename.split("/")[-1]
            if base.lower() == want:
                target = dest / base
                with z.open(info) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out, 1 << 22)
                return target
    raise SystemExit(f"{zpath.name} has no {want}")


def legend_colours(qlr: Path) -> dict[int, dict]:
    """Value -> colour and label from the CEC's QGIS legend file."""
    out = {}
    for entry in ET.parse(qlr).getroot().iter("paletteEntry"):
        value = int(entry.get("value"))
        out[value] = {"rgb": entry.get("color").lstrip("#").upper(),
                      "label": entry.get("label").strip()}
    if sorted(out) != list(CLASSES):
        raise SystemExit(f"{qlr.name}: legend values {sorted(out)}, expected 1-19")
    return out


def vat_table(vat: Path) -> dict[int, dict]:
    """Value -> names (en, es, fr) and pixel count from the ESRI attribute
    table, a dBASE III file read here without a GIS library."""
    import struct
    raw = vat.read_bytes()
    nrec, hlen, rlen = struct.unpack("<IHH", raw[4:12])
    fields, pos = [], 32
    while raw[pos] != 0x0D:
        name = raw[pos:pos + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, raw[pos + 16]))
        pos += 32
    out = {}
    for i in range(nrec):
        rec = raw[hlen + i * rlen: hlen + (i + 1) * rlen]
        if rec[:1] == b"*":
            continue
        row, off = {}, 1
        for name, length in fields:
            cell = rec[off:off + length]
            off += length
            try:
                row[name] = cell.decode("utf-8").strip()
            except UnicodeDecodeError:
                row[name] = cell.decode("cp1252").strip()
        value = int(float(row["Value"]))
        out[value] = {"count": int(float(row["Count"])), "en": row.get("Class_EN", ""),
                      "es": row.get("Class_ES", ""), "fr": row.get("Class_FR", "")}
    return out


def check_colour_table(src, colours: dict[int, dict]) -> dict | None:
    """The GeoTIFF's own colour table against the legend: None when the file
    has no table, else the classes whose colour differs ({value: rgb}). The
    COG takes the legend's colours. A difference of more than 16 levels in a
    channel stops the run: that is another colour, not a rounding."""
    try:
        table = src.colormap(1)
    except ValueError:
        return None
    differ = {}
    for value, c in colours.items():
        got = table[value][:3]
        want = tuple(int(c["rgb"][i:i + 2], 16) for i in (0, 2, 4))
        if tuple(got) != want:
            if max(abs(a - b) for a, b in zip(got, want)) > 16:
                raise SystemExit(f"colour of class {value}: GeoTIFF {got}, legend {want}")
            differ[value] = "{:02X}{:02X}{:02X}".format(*got)
    return differ


def check_grid(src, res: int) -> None:
    t = src.transform
    if (t.a, -t.e, t.b, t.d) != (res, res, 0.0, 0.0):
        raise SystemExit(f"not a north-up {res} m grid: {t}")
    if src.count != 1 or src.dtypes[0] not in ("uint8", "int8", "int16"):
        raise SystemExit(f"expected one uint8, int8 or int16 band, got {src.count} x {src.dtypes}")
    if not src.crs or not src.crs.is_projected or src.crs.linear_units not in ("metre", "meter"):
        raise SystemExit(f"CRS is not projected in metres: {src.crs}")


def palette_vrt(src: Path, out: Path, colours: dict[int, dict]) -> Path:
    """A VRT of the source as uint8, nodata 0, with the CEC's colour table."""
    vrt = out.with_suffix(".vrt")
    # An inner VRT that drops the source's nodata (127 or 128). Without it,
    # GDAL 3.8 computes -stats of a same-type pass-through VRT on the source
    # band, with the source's nodata, so 0 counts as data.
    inner = out.with_suffix(".src.vrt")
    subprocess.run(["gdal_translate", "-q", "-of", "VRT", str(src.resolve()), str(inner)],
                   check=True)
    iroot = ET.parse(inner).getroot()
    for iband in iroot.findall("VRTRasterBand"):
        for old in iband.findall("NoDataValue"):
            iband.remove(old)
    ET.ElementTree(iroot).write(inner)
    subprocess.run(["gdal_translate", "-q", "-of", "VRT", "-ot", "Byte",
                    "-a_nodata", str(NODATA), str(inner), str(vrt)], check=True)
    root = ET.parse(vrt).getroot()
    band = root.find("VRTRasterBand")
    # The CEC's statistics (computed with 0 counted as data) and histograms
    # must not reach the COG: -stats only computes what is missing.
    for old in (band.findall("ColorTable") + band.findall("ColorInterp")
                + band.findall("Metadata") + band.findall("Histograms")):
        band.remove(old)
    interp = ET.Element("ColorInterp")
    interp.text = "Palette"
    table = ET.Element("ColorTable")
    for value in range(256):
        rgb = colours.get(value, {}).get("rgb")
        r, g, b, a = (int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), 255) \
            if rgb else (0, 0, 0, 0)
        ET.SubElement(table, "Entry", {"c1": str(r), "c2": str(g), "c3": str(b), "c4": str(a)})
    band.insert(0, interp)
    band.insert(1, table)
    ET.ElementTree(root).write(vrt)
    return vrt


def translate(src: Path, out: Path, colours: dict[int, dict], threads: int) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp.tif")
    for stale in (tmp, Path(str(tmp) + ".aux.xml"), Path(str(out) + ".aux.xml")):
        stale.unlink(missing_ok=True)
    vrt = palette_vrt(src, out, colours)
    cmd = ["gdal_translate", "-q", "-of", "COG", "-stats"]
    for opt in COG_OPTIONS + [f"NUM_THREADS={threads}"]:
        cmd += ["-co", opt]
    t0 = time.time()
    subprocess.run(cmd + [str(vrt), str(tmp)], check=True,
                   env=dict(os.environ, GDAL_PAM_ENABLED="NO", GDAL_CACHEMAX="2048"))
    vrt.unlink()
    vrt.with_suffix(".src.vrt").unlink()
    tmp.rename(out)
    print(f"  COG written in {time.time() - t0:.0f} s", flush=True)


STAT_TAGS = ("STATISTICS_MINIMUM", "STATISTICS_MAXIMUM", "STATISTICS_MEAN",
             "STATISTICS_STDDEV", "STATISTICS_VALID_PERCENT")


def check_cog(cog: Path) -> None:
    """Statistics embedded in the COG itself, nodata 0, a palette band."""
    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(cog) as dst:
        tags = dst.tags(1)
        missing = [t for t in STAT_TAGS if t not in tags]
        if missing:
            raise SystemExit(f"{cog.name} lacks embedded {', '.join(missing)}")
        if dst.nodata != NODATA or dst.dtypes[0] != "uint8":
            raise SystemExit(f"{cog.name}: nodata {dst.nodata}, dtype {dst.dtypes[0]}")
        dst.colormap(1)


def check_statistics(cog: Path, counts: np.ndarray) -> None:
    """The embedded statistics leave out nodata: they agree with the counts."""
    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(cog) as dst:
        tags = dst.tags(1)
    valid = counts[1:]
    expect = {"STATISTICS_MINIMUM": float(np.flatnonzero(valid)[0] + 1),
              "STATISTICS_MAXIMUM": float(np.flatnonzero(valid)[-1] + 1),
              "STATISTICS_VALID_PERCENT": 100 * valid.sum() / counts.sum()}
    for tag, want in expect.items():
        if abs(float(tags[tag]) - want) > 0.01:
            raise SystemExit(f"{cog.name}: {tag} is {tags[tag]}, the pixels give {want:.3f}")


def compare(src_path: Path, cog_path: Path, threads: int) -> np.ndarray:
    """Pixel counts per class value, after checking every pixel is equal."""
    with rasterio.open(src_path) as src:
        height, width = src.height, src.width
    rows = 256
    bands = [(r, min(rows, height - r)) for r in range(0, height, rows)]

    def one(band):
        r, h = band
        win = Window(0, r, width, h)
        with rasterio.Env(GDAL_CACHEMAX=64), rasterio.open(src_path) as a, \
                rasterio.open(cog_path) as b:
            x, y = a.read(1, window=win), b.read(1, window=win)
        if x.min() < 0 or x.max() > 255 or not np.array_equal(x, y):
            bad = int((x != y).sum())
            raise SystemExit(f"{bad:,} pixels differ in rows {r}..{r + h}")
        return np.bincount(y.ravel(), minlength=256)

    t0 = time.time()
    with ThreadPoolExecutor(min(threads, 12)) as pool:
        counts = sum(pool.map(one, bands))
    print(f"  every pixel equal ({height:,} x {width:,}), {time.time() - t0:.0f} s", flush=True)
    return counts


def html_text(path: Path) -> str:
    """The CEC metadata page (UTF-16 from ArcGIS) as plain lines."""
    raw = path.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8")
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def metadata_facts(path: Path) -> dict:
    """The CEC's summary, description and credits, from the metadata page."""
    text = html_text(path)

    def section(start: str, end: str) -> str:
        a = text.find(f"\n{start}\n")
        b = text.find(f"\n{end}\n", a + 1)
        if a < 0 or b < 0:
            raise SystemExit(f"{path.name}: no '{start}' section before '{end}'")
        return re.sub(r"\s+", " ", text[a + len(start) + 2:b]).strip()

    title = text.splitlines()[0]
    return {"title": title, "summary": section("Summary", "Description"),
            "credits": section("Credits", "Use limitations")}


def citation(path: Path) -> str:
    """The English citation from HowToCite_ComoCitar_CommentCiter.txt."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    m = re.search(r"^EN\s*\n-+\s*\n(.+?)\n\s*(?:-{5,}|\n)", text, re.S | re.M)
    if not m:
        raise SystemExit(f"{path.name}: no English citation")
    return re.sub(r"\s+", " ", m.group(1)).strip()


def convert(eid: str, work: Path, out_dir: Path, threads: int, keep: bool) -> dict:
    eds = upstream.editions()
    if eid not in eds:
        raise SystemExit(f"the CEC atlas links no {eid}: {sorted(eds)}")
    e = eds[eid]
    head = upstream.head(e["url"])
    pdf_head = upstream.head(e["pdf_url"])
    zpath = download(head["url"], head["size"], work / "zips" / Path(e["url"]).name)
    ppath = download(pdf_head["url"], pdf_head["size"], work / "zips" / Path(e["pdf_url"]).name)
    src_dir = work / "src" / eid
    tif, vat, docs = extract(e, zpath, src_dir)
    docs.append(extract_pdf(e, ppath, src_dir))
    facts = {"sha256": digests(zpath)["sha256"]}
    pdf_facts = {"sha256": digests(ppath)["sha256"]}
    if not keep:
        zpath.unlink()
        ppath.unlink()
    qlr = next(d for d in docs if d.name.lower().endswith("_legend_19class_en.qlr"))
    colours = legend_colours(qlr)
    table = vat_table(vat)
    with rasterio.open(tif) as src:
        check_grid(src, e["resolution"])
        table_diff = check_colour_table(src, colours)
        source_nodata = src.nodata
        source_dtype = src.dtypes[0]
    cog = out_dir / eid / f"{stem(e)}.tif"
    translate(tif, cog, colours, threads)
    check_cog(cog)
    counts = compare(tif, cog, threads)
    check_statistics(cog, counts)
    present = [int(v) for v in np.flatnonzero(counts)]
    stray = [v for v in present if v not in (NODATA, *CLASSES)]
    if stray:
        raise SystemExit(f"pixels with values outside 0-19: {stray}")
    differ = [v for v in (NODATA, *CLASSES)
              if table.get(v, {}).get("count", 0) != int(counts[v])]
    if differ:
        raise SystemExit(f"pixel counts differ from the CEC attribute table for {differ}")
    classes = []
    for v in CLASSES:
        row = table.get(v)
        if not row or not row["en"]:
            raise SystemExit(f"the attribute table names no class {v}")
        classes.append({"value": v, "name": colours[v]["label"], "rgb": colours[v]["rgb"],
                        "name_table": row["en"], "name_es": row["es"], "name_fr": row["fr"],
                        "pixels": int(counts[v])})
    with rasterio.open(cog) as dst:
        t = dst.transform
        wkt2 = dst.crs.to_wkt(version="WKT2_2019")
        state_cog = {"name": cog.name, **digests(cog), "shape": [dst.height, dst.width],
                     "transform": [t.a, t.b, t.c, t.d, t.e, t.f], "bbox_native": list(dst.bounds),
                     "wkt2": wkt2,
                     "overview_factors": dst.overviews(1), "options": COG_OPTIONS,
                     "gdal": gdal_version()}
    doc_dir = out_dir / eid / "metadata"
    doc_dir.mkdir(parents=True, exist_ok=True)
    doc_state = []
    for d in docs:
        shutil.copyfile(d, doc_dir / d.name)
        doc_state.append({"name": d.name, **digests(doc_dir / d.name)})
    meta = next(d for d in docs if d.name.lower().endswith("_metadata.html"))
    cite = next(d for d in docs if d.name.lower().startswith("howtocite"))
    state = {
        "id": eid,
        "year": e["year"],
        "resolution": e["resolution"],
        "version": e["version"],
        "page": e["page"],
        "source": {**head, **facts, "member": tif.name, "member_size": tif.stat().st_size,
                   "dtype": source_dtype, "nodata": source_nodata,
                   "colour_table": table_diff is not None,
                   "colour_table_differs": table_diff or {}, "checked": now()},
        "pdf": {**pdf_head, **pdf_facts},
        "cog": state_cog,
        "docs": doc_state,
        "classes": classes,
        "background_pixels": int(counts[NODATA]),
        "pixels": int(counts.sum()),
        "metadata": metadata_facts(meta),
        "citation": citation(cite),
        "converted": now(),
    }
    STATE.mkdir(exist_ok=True)
    path = STATE / f"{eid}.json"
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    if not keep:
        shutil.rmtree(src_dir)
    print(f"{eid}: {path.relative_to(ROOT)} written", flush=True)
    return state


def gdal_version() -> str:
    return subprocess.run(["gdal_translate", "--version"], check=True, capture_output=True,
                          text=True).stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("editions", nargs="+", help="edition ids, e.g. nalcms-2020-30m")
    ap.add_argument("--work", type=Path, required=True,
                    help="scratch directory for the zips and the extracted GeoTIFF")
    ap.add_argument("--out", type=Path, default=ROOT / "work" / "data",
                    help="where the COG and the documents go")
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--keep", action="store_true",
                    help="keep the zips and the extracted GeoTIFF")
    args = ap.parse_args()
    for eid in args.editions:
        convert(eid, args.work, args.out, args.threads, args.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
