# CEC North American Land Cover (NALCMS): Portolan mirror

The build tools and the tracked metadata of a [Portolan](https://www.portolan-sdi.org/)
catalog of the Commission for Environmental Cooperation's North American land
cover maps, made by the [North American Land Change Monitoring System](https://www.cec.org/north-american-land-change-monitoring-system/)
(NALCMS): 19 land cover classes in one legend for Canada, the United States
and Mexico, one cloud-optimized GeoTIFF per edition.

- Published catalog: <https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/catalog.json>
  ([data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/catalog.json),
  [Source Cooperative](https://source.coop/portolan-mirrors/cec-nalcms-land-cover))
- Source: the CEC's [North American Environmental Atlas](https://www.cec.org/north-american-environmental-atlas/),
  one page per edition
- Tracking issue: [portolan-data#200](https://github.com/portolan-sdi/portolan-data/issues/200)
- Contact: nissim@radiant.earth

## What it publishes

Two collections, one per resolution, with one STAC item per edition:

| Collection | Editions | Imagery |
|---|---|---|
| `land-cover-30m` | 2010 (version 3), 2015 (version 4), 2020 (version 2) | Landsat; RapidEye over Mexico in 2015 |
| `land-cover-250m` | 2005 (version 3), 2010 (version 2) | MODIS |

The CEC has no 30 m map of 2005. Its 2005 map is the 250 m MODIS one, so the
250 m collection holds it, with the 2010 250 m map that shares its method.

Each item has:

- the edition's COG: the CEC's class codes as uint8, the CEC's legend colours
  as a colour table, DEFLATE, 512 px blocks, mode-resampled overviews,
  nodata 0, and the CEC's Lambert azimuthal equal-area projection. Every
  pixel is compared with the CEC's GeoTIFF after conversion, and every
  class's pixel count with the CEC's attribute table;
- a Web Mercator RGBA overview at zoom 8;
- for the newest edition of each resolution, a Web Mercator COG of the class
  codes, which the collection's MapLibre style draws above zoom 8: zoom 10
  for 250 m (finer than the source pixels everywhere) and zoom 12 for 30 m
  (37 m on the ground at the map's southern edge, 30 m at 38 N, finer to
  the north);
- the CEC's documents from the zips: metadata page, citation file, terms of
  use, class definitions, QGIS and ArcGIS legends, and the PDF map. The
  source zips are linked (`via`).

Each collection has `items.parquet` (stac-geoparquet), the class dictionary
in `classification:classes`, a style and a thumbnail.

The CEC serves each edition only as a zip, which no client can read by
range, and publishes no COG or STAC. GEO BON's STAC API lists a COG of the
2020 30 m map on `object-arbutus.alliancecan.ca`, but that host sends no CORS
headers (a cross-origin `Range` GET returns 206 with no
`Access-Control-Allow-Origin`), so a browser cannot read it, and GEO BON has
no other edition. So this mirror hosts converted copies. GEO BON labels the
map CC-0; the CEC's terms of use say CC BY 4.0, which this catalog uses. The
per-country zips, the CEC's change maps and the Hawaii GeoTIFF of the 250 m
zips are out of scope.

## Build

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), GDAL's
command-line tools (`apt install gdal-bin`, with `gdal_edit.py`), and
Node.js 22.12.0 or newer for the STAC validator.

```bash
uv venv -p 3.12 .venv
uv pip install -p .venv -r requirements.txt 'rashid>=0.5.2,<0.6.0'
npm install --global stac-node-validator@2.0.0
source .venv/bin/activate
python tools/convert.py nalcms-2005-250m nalcms-2010-250m --work /scratch/cec --out work/data
python tools/convert.py nalcms-2010-30m nalcms-2015-30m nalcms-2020-30m --work /scratch/cec --out work/data
python tools/make_overview.py nalcms-2005-250m nalcms-2010-30m nalcms-2015-30m --data work/data
python tools/make_overview.py nalcms-2010-250m nalcms-2020-30m --data work/data --web
python tools/make_thumbnail.py work/data/nalcms-2020-30m/overview.tif catalog/land-cover-30m/thumbnail.png 30
python tools/make_thumbnail.py work/data/nalcms-2010-250m/overview.tif catalog/land-cover-250m/thumbnail.png 250
python tools/build_catalog.py --data work/data
CI_LIGHT=1 python tests/run_all.py
```

Without `--data`, the build rewrites only the metadata, from `state/`. A
machine without every edition's files gates with `CI_LIGHT=1`, which skips
the link check of the git-ignored data files (COGs, overviews, the CEC's
documents).

| Tool | Does |
|---|---|
| `tools/upstream.py` | Finds the land cover pages of the CEC's atlas and HEADs each edition's zip |
| `tools/convert.py` | Downloads an edition, writes the COG, compares every pixel, writes `state/<edition>.json` |
| `tools/make_overview.py` | Builds an edition's web overview and footprint; with `--web`, its full-resolution web COG |
| `tools/make_thumbnail.py` | Renders a collection thumbnail over Esri World Light Gray (30 m: North America; 250 m: the prairies and Great Lakes) |
| `tools/icon.py` | Draws the catalog icon from four NALCMS class colours (not a CEC logo) |
| `tools/build_catalog.py` | Writes every STAC object, index, README, agent guide and style |
| `tools/quickstart.py` | Runs the documented quickstart against the publication and records its output |
| `tools/sync.py` | Finds the editions the CEC added or revised and runs the steps above for them |
| `tools/preflight.py` | Refuses a publish of an incomplete tree or of files that do not match their metadata |
| `tools/publish.py` | Uploads the catalog: data, then metadata, then the root |
| `tools/compare_published.py` | Compares the publication with main, or detects a bucket ahead of git |

## Publishing

`tools/publish.py` publishes `catalog/` and nothing else. `tools/build_catalog.py
--data work/data` links each edition's files into its item directory (git
ignores them), so they upload with the metadata. Uploads go in four phases,
each only after the one before succeeded: data; item JSON and the other leaf
documents; the indexes (`items.parquet`, the collection JSON); the root
catalog. Change detection compares sizes and ETags with the bucket listing. Files of
64 MB or more upload in 64 MB parts, and their compound ETag is recomputed
locally at that part size, so a rebuilt COG uploads even when its size is
unchanged. Nothing is ever deleted.

From the VM, through the data.source.coop gateway with the
`source-coop-proxy` AWS profile (`credential_process = source-coop creds`).
Do not export `source-coop creds` into the shell: exported keys win over the
profile.

```bash
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy            # dry run
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy --confirm
```

In CI, `.github/workflows/publish.yml` publishes main after every push with the
org's OIDC role (`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors`).
The repository stores no secret.

## How this mirror stays current

The CEC publishes a 30 m map every five years and revises editions in
between: the three 30 m editions mirrored here (2010 version 3, 2015
version 4, 2020 version 2) are 2024 reissues, per their metadata pages. `.github/workflows/sync.yml` runs every
Wednesday with no agent or person in the loop:

1. It asks the CEC site's search API for land cover atlas pages, reads each
   page's North American GeoTIFF zip link (which names the year, version and
   resolution), and sends one HEAD request per zip.
2. An edition with no `state/` file is new (a 2025 map, say). An edition
   whose version, zip URL or zip size changed was revised. Only these are
   rebuilt. A changed `Last-Modified` with the same size is only reported:
   every zip's `Last-Modified` is 2026-09-15, long after the editions'
   publication dates (2013 to 2024), so a date alone is no sign of a
   revision.
3. For each due edition the runner downloads the zips, converts, compares
   every pixel and class count, and builds the overview. For the newest
   edition of a resolution it also builds the web COG and the thumbnail.
   Then it regenerates the tree.
4. The job gates the tree with the CI tests and publishes it: the edition's
   files first, the root catalog last. A second job commits `state/` and the
   tracked metadata. A third checks the publication against main and runs the
   documented queries. A fourth opens an issue when something fails, a
   "Manual rebuild needed" issue when the runner lacks disk, and a notice
   when an edition was published.

Most weeks nothing is due, and the job stops after about a dozen requests.

**Runner capacity.** A 30 m edition is a 3.9 GB zip holding a 3.4 GB GeoTIFF
of 66 billion pixels. Converting one needs about 16 GB of scratch, and the
newest edition's web COG another 12 GB. `tools/sync.py` checks the free disk
for all due editions at once and, when they do not fit, converts nothing and
the workflow opens the "Manual rebuild needed" issue. On this repository's
build VM (16 threads) a 30 m edition took about 11 minutes to write and 10
to check pixel by pixel. To rebuild by hand on a larger machine:

```bash
python tools/sync.py --edition nalcms-2025-30m --work /scratch/cec
CI_LIGHT=1 python tests/run_all.py
env -u AWS_PROFILE python tools/publish.py --via-proxy --confirm
python tools/quickstart.py && python tools/build_catalog.py
env -u AWS_PROFILE python tools/publish.py --via-proxy --confirm
git add state catalog tools/quickstart_output.json
git commit -m "chore(sync): add NALCMS land cover nalcms-2025-30m"
git push origin main
```

Push right after the publish: until `state/` on main has the edition, the
bucket is ahead of main, `publish.yml` refuses to publish, and the next sync
treats the edition as new again.

A new edition changes the README quickstart output, and the docs check fails
until it matches: run `tools/quickstart.py` and rebuild, as above. Review the
edition notes in `YEAR_NOTES` (tools/build_catalog.py) too.

GitHub disables a scheduled workflow after 60 days without repository
activity, and the CEC is quiet for years at a time. Check the Actions tab now
and then, and re-enable the schedule if GitHub disabled it.

## License

The code in this repository is under the [LICENSE](LICENSE). The data is the
CEC's, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) per its
terms of use; cite each edition as its item's `sci:citation` gives it.
