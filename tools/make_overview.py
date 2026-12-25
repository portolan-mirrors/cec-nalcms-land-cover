"""Build an edition's Web Mercator overview (and, for the newest 30 m edition,
its full-resolution web COG) from its COG, and record them in the state.

``overview.tif`` is an 8-bit RGBA DEFLATE COG in Web Mercator, the
projection maplibre-cog-protocol needs: the class grid warped with ``mode``
resampling from the COG's own mode overviews to zoom 8 (about 611 m a pixel
at the equator, 390 m at 50 N), coloured with the CEC's legend, alpha 0 for
the background. Its pixels are colours, not class codes.

``web.tif`` (``--web``, the newest edition of each resolution) is the class
grid in Web Mercator: zoom 10 for 250 m (153 m at the equator, so finer than
250 m everywhere), zoom 12 for 30 m (38 m at the equator; on the ground 37 m
at the map's southern edge near 14.5 N, 30 m at 38 N, 25 m at 50 N, finer
to the north). Zoom 13 would be finer everywhere but four times the size. One uint8 band of CEC class
codes with the CEC's colour table, nodata 0, internal overviews, empty blocks
left sparse. It lets a MapLibre style reach full resolution, which the native
Lambert grid cannot do in a browser map.

North America crosses the antimeridian (the western Aleutians lie at
172-180 E). Both grids extend west of -180 degrees, where Web Mercator x is
below -20037508 m, as GDAL and the data browser draw it, so no island is cut.

The data footprint (the lon/lat box of the classified pixels, padded by one
overview pixel) becomes the item's bbox, its west edge clamped to -180.

    python tools/make_overview.py nalcms-2020-30m --data work/data [--web]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import ColorInterp

sys.path.insert(0, str(Path(__file__).resolve().parent))
from convert import STATE, digests  # noqa: E402

R = 6378137.0
Z0 = 2 * math.pi * R / 256        # metres a pixel at zoom 0
ZOOM = 8
WEB_ZOOM = {30: 12, 250: 10}
# Lon/lat window of the grids: from 172 E (as -188) to 50 W, 13 N to 84 N.
WINDOW = (-188.0, 13.0, -50.0, 84.0)
MERC_OVER = ("+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 "
             "+units=m +nadgrids=@null +over +wktext +no_defs")


def merc(lon: float, lat: float) -> tuple[float, float]:
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def lonlat(x: float, y: float) -> tuple[float, float]:
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def extent(res: float) -> list[float]:
    """The window in Web Mercator metres, snapped outward to the zoom's pixel grid."""
    x0, y0 = merc(WINDOW[0], WINDOW[1])
    x1, y1 = merc(WINDOW[2], WINDOW[3])
    snap = lambda v, f: f(v / res) * res  # noqa: E731
    return [snap(x0, math.floor), snap(y0, math.floor), snap(x1, math.ceil), snap(y1, math.ceil)]


def warp(src: Path, out: Path, zoom: int, threads: int, extra: list[str] | None = None) -> None:
    """The class grid in Web Mercator at the zoom, mode-resampled, tagged EPSG:3857."""
    res = Z0 / 2 ** zoom
    cmd = ["gdalwarp", "-q", "-overwrite", "-t_srs", MERC_OVER,
           "-te", *map(repr, extent(res)), "-tr", repr(res), repr(res), "-r", "mode",
           "-srcnodata", "0", "-dstnodata", "0", "-multi", "-wo", f"NUM_THREADS={threads}",
           "-wm", "2048", "-co", "TILED=YES", "-co", "BLOCKXSIZE=512", "-co", "BLOCKYSIZE=512",
           "-co", "COMPRESS=DEFLATE", "-co", "BIGTIFF=YES", "-co", "SPARSE_OK=TRUE",
           *(extra or []), str(src), str(out)]
    subprocess.run(cmd, check=True, env=dict(os.environ, GDAL_CACHEMAX="2048"))
    subprocess.run(["gdal_edit.py", "-a_srs", "EPSG:3857", str(out)], check=True)


def legend(state: dict) -> np.ndarray:
    lut = np.zeros((256, 4), np.uint8)
    for c in state["classes"]:
        rgb = c["rgb"]
        lut[c["value"]] = (int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), 255)
    return lut


def rgba_statistics(counts: np.ndarray, lut: np.ndarray) -> list[dict]:
    """GDAL STATISTICS_* of each RGBA band from the class histogram: colour
    bands over the opaque pixels (as GDAL does with an alpha mask), alpha
    over all of them."""
    counts = counts.astype(np.float64)
    opaque = np.where(lut[:, 3] > 0, counts, 0)
    out = []
    for band in range(4):
        weights = counts if band == 3 else opaque
        values = lut[:, band].astype(np.float64)
        n = weights.sum()
        present = weights > 0
        mean = float((weights * values).sum() / n) if n else 0.0
        std = float(np.sqrt((weights * (values - mean) ** 2).sum() / n)) if n else 0.0
        out.append({
            "STATISTICS_MINIMUM": f"{values[present].min():g}" if n else "0",
            "STATISTICS_MAXIMUM": f"{values[present].max():g}" if n else "0",
            "STATISTICS_MEAN": f"{mean:.6f}",
            "STATISTICS_STDDEV": f"{std:.6f}",
            "STATISTICS_VALID_PERCENT": f"{100 * n / counts.sum():.4f}",
        })
    return out


def write_rgba(grid: np.ndarray, transform, lut: np.ndarray, out: Path, tags: dict) -> None:
    rgba = np.moveaxis(lut[grid], -1, 0)
    prof = {
        "driver": "COG", "width": grid.shape[1], "height": grid.shape[0], "count": 4,
        "dtype": "uint8", "crs": "EPSG:3857", "transform": transform,
        "compress": "DEFLATE", "level": 9, "blocksize": 512, "photometric": "RGB",
        "overview_resampling": "nearest", "bigtiff": "IF_SAFER",
    }
    with rasterio.open(out, "w", **prof) as dst:
        dst.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                           ColorInterp.alpha]
        dst.write(rgba)
        dst.update_tags(**tags)
        counts = np.bincount(grid.ravel(), minlength=256)
        for band, stats in enumerate(rgba_statistics(counts, lut), start=1):
            dst.update_tags(band, **stats)


def footprint(grid: np.ndarray, transform) -> list[float]:
    rows = np.flatnonzero(grid.any(axis=1))
    cols = np.flatnonzero(grid.any(axis=0))
    r0, r1 = max(rows[0] - 1, 0), min(rows[-1] + 2, grid.shape[0])
    c0, c1 = max(cols[0] - 1, 0), min(cols[-1] + 2, grid.shape[1])
    west, north = lonlat(*(transform * (c0, r0)))
    east, south = lonlat(*(transform * (c1, r1)))
    return [round(max(west, -180.0), 4), round(south, 4), round(east, 4), round(north, 4)], \
        round(west, 4)


def grid_record(path: Path, ds) -> dict:
    t = ds.transform
    return {"name": path.name, **digests(path), "shape": [ds.height, ds.width],
            "transform": [t.a, t.b, t.c, t.d, t.e, t.f]}


def build_overview(state: dict, data: Path, threads: int) -> None:
    edir = data / state["id"]
    cog = edir / state["cog"]["name"]
    zoom = ZOOM
    out = edir / "overview.tif"
    with tempfile.TemporaryDirectory(dir=edir) as tmpdir:
        grid_path = Path(tmpdir) / "grid.tif"
        warp(cog, grid_path, zoom, threads)
        with rasterio.open(grid_path) as ds:
            grid, transform = ds.read(1), ds.transform
    tags = {"source": state["source"]["url"], "edition": state["id"],
            "resampling": f"mode, from the COG's mode overviews, to Web Mercator zoom {zoom}"}
    write_rgba(grid, transform, legend(state), out, tags)
    with rasterio.open(out) as ds:
        state["overview"] = {**grid_record(out, ds), "zoom": zoom}
    state["footprint"], state["west_unclamped"] = footprint(grid, transform)
    print(f"{state['id']}: overview {grid.shape[1]} x {grid.shape[0]} at zoom {zoom}, "
          f"footprint {state['footprint']} (west {state['west_unclamped']})", flush=True)


def build_web(state: dict, data: Path, threads: int) -> None:
    zoom = WEB_ZOOM[state["resolution"]]
    edir = data / state["id"]
    cog = edir / state["cog"]["name"]
    out = edir / "web.tif"
    with tempfile.TemporaryDirectory(dir=edir) as tmpdir:
        grid_path = Path(tmpdir) / "web-grid.tif"
        warp(cog, grid_path, zoom, threads)
        tmp = out.with_name("web.tmp.tif")
        cmd = ["gdal_translate", "-q", "-of", "COG", "-stats"]
        for opt in ("COMPRESS=DEFLATE", "LEVEL=6", "BLOCKSIZE=512", "BIGTIFF=YES",
                    "SPARSE_OK=TRUE", "OVERVIEW_RESAMPLING=MODE", "STATISTICS=YES",
                    f"NUM_THREADS={threads}"):
            cmd += ["-co", opt]
        subprocess.run(cmd + [str(grid_path), str(tmp)], check=True,
                       env=dict(os.environ, GDAL_PAM_ENABLED="NO", GDAL_CACHEMAX="2048"))
        tmp.rename(out)
    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(out) as ds:
        if "STATISTICS_VALID_PERCENT" not in ds.tags(1) or ds.nodata != 0:
            raise SystemExit("web.tif lacks embedded statistics or nodata 0")
        ds.colormap(1)
        state["web"] = {**grid_record(out, ds), "zoom": zoom,
                        "overview_factors": ds.overviews(1)}
    print(f"{state['id']}: web COG {state['web']['shape']} at zoom {zoom}, "
          f"{state['web']['size'] / 1e9:.2f} GB", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("editions", nargs="+")
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--web", action="store_true",
                    help="also build the full-resolution web COG (newest edition of a resolution)")
    ap.add_argument("--no-overview", action="store_true")
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 2)
    args = ap.parse_args()
    for eid in args.editions:
        path = STATE / f"{eid}.json"
        state = json.loads(path.read_text())
        if not args.no_overview:
            build_overview(state, args.data, args.threads)
        if args.web:
            build_web(state, args.data, args.threads)
        path.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
