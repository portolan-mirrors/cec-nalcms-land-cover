# North American Land Cover, 30 m (Landsat): agent guide

One item per edition (2010, 2015, 2020). Each item's `data` asset is one North American COG of NALCMS class codes at 30 m. The human README, with the class table and the CEC's caveats, is [README.md](README.md).

## Find an edition's file

```sql
SELECT id, "nalcms:year" AS year, "nalcms:version" AS version,
       assets.data.href AS cog, assets.data."file:size" AS bytes
FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet')
ORDER BY year;
```

The hrefs are absolute HTTPS URLs on data.source.coop, which serves byte ranges and CORS. No credentials are needed.

## Reading the rasters

- CRS: Lambert azimuthal equal-area, centre 45 N 100 W, on the WGS 84 ellipsoid. It has no EPSG code: the WKT is the item's `proj:wkt2`, and GDAL reads it from the file. Equal-area, so every pixel is 900 m2. Reproject your geometry to the raster's CRS rather than the raster to lon/lat: warping a class map resamples it.
- Values are uint8 class codes 1-19; 0 is outside the map and is nodata. The code list is `item_assets.data.classification:classes` in collection.json.
- Every edition shares one grid, so the same window reads the same pixels in each edition.
- The `overview` and `web` assets are for maps (Web Mercator, resampled). Count pixels only in `data`.
- A 30 m edition is 66.0 billion pixels and 3.69 to 3.85 GB: window to your area. The internal overviews are mode-resampled class codes, so a decimated read (`out_shape=`) keeps codes valid.

## Recipe: urban land in a window, every edition

```python
import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet"
rows = duckdb.execute(f"""
    SELECT "nalcms:year", assets.data.href FROM read_parquet('{items}')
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
    urban = (codes == 17).sum() * 900 / 1e6
    print(f"{year}: urban and built-up {urban:,.1f} km2 of {codes.size * 900 / 1e6:,.0f} km2")
```

Change the class code for another class (15 Cropland, 14 Wetland, 1 to 6 forests). Differences between editions mix real change with changes of method and input imagery: each country mapped each edition with its own inputs, and the CEC revised them between versions (README, Accuracy and limitations).

## Provenance and freshness

Converted from the CEC's atlas zips; each item records the zip's size and `Last-Modified` (`nalcms:source_updated`) and links the zip (`via`). A weekly job checks the atlas for new editions and versions; see the [repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover).
