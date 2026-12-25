"""Unit tests of the conversion checks, on tiny synthetic rasters and files. No network.

    python tests/test_convert.py
"""
from __future__ import annotations

import struct
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import convert  # noqa: E402
import make_overview  # noqa: E402

FAILURES: list[str] = []
LAEA = ("+proj=laea +lat_0=45 +lon_0=-100 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
EDITION = {"year": 2030, "version": 1, "resolution": 30}


def check(ok: bool, what: str) -> None:
    if not ok:
        FAILURES.append(what)


def write(path: Path, data: np.ndarray, res=30.0, nodata=None) -> Path:
    with rasterio.open(path, "w", driver="GTiff", width=data.shape[1], height=data.shape[0],
                       count=1, dtype=data.dtype, crs=LAEA, nodata=nodata,
                       transform=from_origin(-4410000, 4310000, res, res)) as dst:
        dst.write(data, 1)
    return path


def raises(fn, *args) -> bool:
    try:
        fn(*args)
    except SystemExit:
        return True
    return False


def colours() -> dict[int, dict]:
    return {v: {"rgb": f"{v * 10:02X}{v * 5:02X}{v:02X}", "label": f"Class {v}"}
            for v in range(1, 20)}


def test_compare(tmp: Path) -> None:
    data = (np.arange(600 * 300) % 20).astype(np.uint8).reshape(600, 300)
    a = write(tmp / "a.tif", data)
    b = write(tmp / "b.tif", data.copy())
    counts = convert.compare(a, b, 2)
    check(counts.tolist() == np.bincount(data.ravel(), minlength=256).tolist(),
          "compare returns the per-value counts of identical rasters")
    changed = data.copy()
    changed[599, 299] ^= 1
    c = write(tmp / "c.tif", changed)
    check(raises(convert.compare, a, c, 2), "compare stops on one differing pixel")
    wide = write(tmp / "i16.tif", data.astype(np.int16))
    check(convert.compare(wide, b, 2).sum() == data.size, "int16 source equals uint8 COG")


def test_translate(tmp: Path) -> None:
    """The COG is uint8 with the legend's colour table, nodata 0, and fresh
    embedded statistics; the source's own statistics do not survive."""
    data = (np.arange(256 * 256) % 20).astype(np.int16).reshape(256, 256)
    src = write(tmp / "src.tif", data, nodata=128)
    with rasterio.open(src, "r+") as ds:
        ds.update_tags(1, STATISTICS_MINIMUM="0", STATISTICS_MEAN="99")
    out = tmp / "out" / "cog.tif"
    convert.translate(src, out, colours(), 2)
    check(not raises(convert.check_cog, out), "the COG passes check_cog")
    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(out) as ds:
        tags = ds.tags(1)
        check(ds.nodata == 0 and ds.dtypes[0] == "uint8", "uint8, nodata 0")
        check(tags.get("STATISTICS_MINIMUM") == "1", f"statistics recomputed: {tags}")
        cmap = ds.colormap(1)
        check(cmap[5][:3] == (50, 25, 5) and cmap[0][3] == 0, "legend colour table, 0 clear")
        check(np.array_equal(ds.read(1), data.astype(np.uint8)), "values unchanged")


def test_check_grid(tmp: Path) -> None:
    ok = write(tmp / "g.tif", np.zeros((4, 4), np.uint8))
    with rasterio.open(ok) as src:
        check(not raises(convert.check_grid, src, 30), "a 30 m LAEA grid passes")
        check(raises(convert.check_grid, src, 250), "a 30 m grid is not a 250 m one")


def test_colour_table(tmp: Path) -> None:
    path = write(tmp / "p.tif", np.zeros((4, 4), np.uint8))
    with rasterio.open(path) as src:
        check(convert.check_colour_table(src, colours()) is None, "no table: None")
    with rasterio.open(path, "r+") as ds:
        cmap = {v: tuple(int(c["rgb"][i:i + 2], 16) for i in (0, 2, 4)) + (255,)
                for v, c in colours().items()}
        cmap[2] = (cmap[2][0] + 1, *cmap[2][1:])
        ds.write_colormap(1, cmap)
    with rasterio.open(path) as src:
        check(list(convert.check_colour_table(src, colours())) == [2], "a one-level change")
    with rasterio.open(path, "r+") as ds:
        cmap[3] = (255, 255, 255, 255)
        ds.write_colormap(1, cmap)
    with rasterio.open(path) as src:
        check(raises(convert.check_colour_table, src, colours()), "another colour stops")


def dbf(rows: list[tuple]) -> bytes:
    fields = [("Value", "N", 10), ("Count", "N", 19), ("Class_EN", "C", 60),
              ("Class_ES", "C", 60), ("Class_FR", "C", 60)]
    rlen = 1 + sum(f[2] for f in fields)
    hlen = 32 + 32 * len(fields) + 1
    out = struct.pack("<BBBBIHH20x", 3, 26, 1, 1, len(rows), hlen, rlen)
    for name, typ, length in fields:
        out += name.encode().ljust(11, b"\0") + typ.encode() + b"\0" * 4 + bytes([length, 0]) \
            + b"\0" * 14
    out += b"\r"
    for row in rows:
        rec = b" "
        for (name, typ, length), v in zip(fields, row):
            text = str(v).encode("utf-8")
            rec += text.rjust(length) if typ == "N" else text.ljust(length)
        out += rec
    return out + b"\x1a"


def test_vat_table(tmp: Path) -> None:
    path = tmp / "t.vat.dbf"
    path.write_bytes(dbf([(0, 5, "", "", ""), (19, 7, "Snow and Ice", "Nieve y hielo",
                                                   "Neige et glace")]))
    t = convert.vat_table(path)
    check(t[0]["count"] == 5 and t[19] == {"count": 7, "en": "Snow and Ice",
                                          "es": "Nieve y hielo", "fr": "Neige et glace"},
          f"the attribute table reads back, accents included: {t}")


def test_legend(tmp: Path) -> None:
    entries = "".join(f'<paletteEntry label="C{v}" value="{v}" color="#0a0b0c" alpha="255"/>'
                      for v in range(1, 20))
    path = tmp / "l.qlr"
    path.write_text(f"<qlr><rasterrenderer><colorPalette>{entries}</colorPalette>"
                    "</rasterrenderer></qlr>")
    got = convert.legend_colours(path)
    check(got[7] == {"rgb": "0A0B0C", "label": "C7"}, f"legend colours read: {got[7]}")
    path.write_text("<qlr><paletteEntry label='x' value='1' color='#000000'/></qlr>")
    check(raises(convert.legend_colours, path), "a legend without 19 classes stops")


def test_extract(tmp: Path) -> None:
    zpath = tmp / "e.zip"
    stem = convert.stem(EDITION)
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr(f"x/{stem}/data/{stem}.tif", b"tif")
        z.writestr(f"x/{stem}/data/{stem}.tif.vat.dbf", b"dbf")
        z.writestr(f"x/{stem}/data/{stem}.tif.ovr", b"ovr")
        z.writestr("x/Terms of use.doc", b"terms")
        z.writestr("x/HowToCite_ComoCitar_CommentCiter.txt", b"cite")
        z.writestr("x/Hawaii_NALCMS/NALCMS Class Definitions.doc", b"hawaii")
        z.writestr(f"x/{stem}/NALCMS Class Definitions.doc", b"defs")
    tif, vat, docs = convert.extract(EDITION, zpath, tmp / "src")
    check(tif.name == f"{stem}.tif" and vat.name.endswith(".vat.dbf"), "tif and vat found")
    check([d.name for d in docs] == ["HowToCite_ComoCitar_CommentCiter.txt",
                                     "NALCMS_Class_Definitions.doc", "Terms_of_use.doc"],
          f"documents kept, spaces replaced, Hawaii and .ovr skipped: {[d.name for d in docs]}")
    check((tmp / "src" / "NALCMS_Class_Definitions.doc").read_bytes() == b"defs",
          "the North American class definitions, not Hawaii's")


def test_citation(tmp: Path) -> None:
    path = tmp / "HowToCite.txt"
    path.write_text("EN\n-----\nCEC. 2024. \"Land Cover\".\nEd. 2.0.\n\n-----\n\nES\n-----\nCCA.\n")
    check(convert.citation(path) == "CEC. 2024. \"Land Cover\". Ed. 2.0.", "English citation")


def test_overview_helpers() -> None:
    res = make_overview.Z0 / 2 ** 8
    w, s, e, n = make_overview.extent(res)
    check(w < -20037508 and all(abs(v / res - round(v / res)) < 1e-6 for v in (w, s, e, n)),
          "the window crosses the antimeridian and snaps to the zoom grid")
    lut = np.zeros((256, 4), np.uint8)
    lut[1] = (10, 20, 30, 255)
    counts = np.zeros(256)
    counts[0], counts[1] = 3, 1
    stats = make_overview.rgba_statistics(counts, lut)
    check(stats[0]["STATISTICS_MEAN"] == "10.000000" and stats[3]["STATISTICS_VALID_PERCENT"]
          == "100.0000", "RGBA statistics: colour over opaque pixels, alpha over all")
    grid = np.zeros((10, 10), np.uint8)
    grid[4:6, 4:6] = 1
    from rasterio.transform import from_origin as fo
    box, west = make_overview.footprint(grid, fo(-21000000, 2000000, 100000, 100000))
    check(box[0] == -180.0 and west < -180, f"footprint clamps west at -180: {box}, {west}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for fn in (test_compare, test_translate, test_check_grid, test_colour_table,
                   test_vat_table, test_legend, test_extract, test_citation):
            sub = tmp / fn.__name__
            sub.mkdir()
            fn(sub)
    test_overview_helpers()
    if FAILURES:
        print("\n".join(f"FAIL {f}" for f in FAILURES))
        return 1
    print("conversion checks ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
