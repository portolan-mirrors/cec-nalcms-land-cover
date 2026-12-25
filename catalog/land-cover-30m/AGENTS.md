# North American Land Cover, 30 m (Landsat): agent guide

Editions 2010, 2015, 2020, one item each, whose `data` asset is one North American COG of class codes at 30 m. Rules that hold for both collections are in the [catalog guide](../AGENTS.md); the class table and the CEC's caveats are in the [README](README.md), whose quickstart measures one class in a window across editions.

```sql
SELECT id, "nalcms:year" AS year, "nalcms:version" AS version,
       assets.data.href AS cog, assets.data."file:size" AS bytes
FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet')
ORDER BY year;
```

## This collection's grid

- Lambert azimuthal equal-area, centre 45 N 100 W, on the WGS 84 ellipsoid. No EPSG code: use the item's `proj:wkt2`. Each pixel is 900 m2.
- 255,000 rows by 259,000 columns, shared by every edition here.
- Window every read: an edition is too large to load whole. The internal overviews are mode-resampled class codes, so a decimated read (`out_shape=`) keeps codes valid.
- Sibling: [North American Land Cover, 250 m (MODIS)](../land-cover-250m/AGENTS.md), `https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet`. Do not compare its pixels with these in one change analysis.

## Recipe: the largest class transitions between the first and last edition

```python
import json
import urllib.request

import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet"
collection = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/collection.json"
names = {c["value"]: c["title"] for c in json.load(urllib.request.urlopen(
    collection))["item_assets"]["data"]["classification:classes"]}
(first, a), *_, (last, b) = duckdb.execute(f"""
    SELECT "nalcms:year", assets.data.href FROM read_parquet('{items}')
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
    print(f"{names[p // 100]} -> {names[p % 100]}: {n * 900 / 1e6:,.1f} km2 "
          f"({first} to {last})")
```

Differences between editions mix real change with changes of method and input imagery: each country mapped each edition with its own inputs, and the CEC revised them between versions. The README's Accuracy and limitations has more.
