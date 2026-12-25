# North American Land Cover, 250 m (MODIS): agent guide

Editions 2005, 2010, one item each, whose `data` asset is one North American COG of class codes at 250 m. Rules that hold for both collections are in the [catalog guide](../AGENTS.md); the class table and the CEC's caveats are in the [README](README.md), whose quickstart measures one class in a window across editions.

```sql
SELECT id, "nalcms:year" AS year, "nalcms:version" AS version,
       assets.data.href AS cog, assets.data."file:size" AS bytes
FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet')
ORDER BY year;
```

## This collection's grid

- Lambert azimuthal equal-area, centre 45 N 100 W, on a sphere of radius 6,370,997 m (not the 30 m maps' ellipsoid, so the two grids do not align). No EPSG code: use the item's `proj:wkt2`. Each pixel is 62,500 m2.
- 35,000 rows by 37,000 columns, shared by every edition here.
- An edition is small enough to read whole (`file:size`).
- Sibling: [North American Land Cover, 30 m (Landsat)](../land-cover-30m/AGENTS.md), `https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet`. Do not compare its pixels with these in one change analysis.

## Recipe: the largest class transitions between the first and last edition

```python
import json
import urllib.request

import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet"
collection = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/collection.json"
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
    print(f"{names[p // 100]} -> {names[p % 100]}: {n * 62500 / 1e6:,.1f} km2 "
          f"({first} to {last})")
```

The CEC made the 2010 map by updating the 2005 one where each country detected change: "This 2010 data set was produced by updating the 2005 data to show land cover changes as determined from more recent data." A difference between the editions is that mapped change, with each country's own method and error: for Mexico's change mask the CEC reports "the overall accuracy was 80 percent, with a commission error rate of 20 percent and a omission error rate of 50 percent". The README's Accuracy and limitations has more.
