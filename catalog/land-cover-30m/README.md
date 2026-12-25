# North American Land Cover, 30 m (Landsat)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/collection.json) · [Source repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover) · [Report a problem](https://github.com/portolan-mirrors/cec-nalcms-land-cover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/cec-nalcms-land-cover)

The Commission for Environmental Cooperation (CEC) and its partners in the [North American Land Change Monitoring System](https://www.cec.org/north-american-land-change-monitoring-system/) (NALCMS) map land cover across Canada, the United States and Mexico in one legend of 19 classes. Each country maps itself (Canada's CCRS; the USGS; Mexico's CONABIO, CONAFOR and INEGI) and the CEC merges the national maps into one continental map. In the CEC's words: "This map presents North American land cover at 30-meter resolution, providing a harmonized view of the physical cover of Earth's surface across Canada, the United States, and Mexico. Land cover information reflects 2020 conditions for Canada, the United States and Mexico, based on Landsat 8 satellite imagery and produced through the North American Land Change Monitoring System (NALCMS)."

This collection holds the three 30 m editions, 2010 to 2020, each a single North American cloud-optimized GeoTIFF converted from the CEC's atlas download. The 250 m editions are the sibling collection [North American Land Cover, 250 m (MODIS)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/collection.json). The agent guide is [AGENTS.md](AGENTS.md).

<!--
SELECT "nalcms:year" FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet')
WHERE "nalcms:year" NOT IN (2010, 2015, 2020)
UNION ALL
SELECT "nalcms:year" FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet') GROUP BY 1 HAVING count(*) > 1
UNION ALL
SELECT 0 FROM (SELECT count(*) AS n FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet')) WHERE n <> 3
-->

## What is in each item

| Asset | What it is |
|---|---|
| `data` | The class codes: one uint8 band, the CEC's colour table embedded, nodata 0, 30 m, in the CEC's Lambert azimuthal equal-area projection |
| `overview` | A Web Mercator RGBA picture at zoom 8 for maps |
| `web` | The newest edition only: the class codes in Web Mercator at zoom 12 (37 m on the ground at the map's southern edge, 30 m at 38 N and finer to the north), which the style draws above zoom 8 |
| `metadata-html`, `citation`, `terms-of-use`, `class-definitions*`, `legend-qgis-*`, `legend-arcgis-*`, `map-pdf` | The CEC's documents from the edition's zips, copied unchanged |

| Edition | Version | Source imagery | COG size | Grid (rows x columns) |
|---|---:|---|---:|---|
| [2010](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/nalcms-2010-30m/nalcms-2010-30m.json) | 3 | Landsat | 3.69 GB | 255,000 x 259,000 |
| [2015](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/nalcms-2015-30m/nalcms-2015-30m.json) | 4 | Landsat; RapidEye over Mexico | 3.75 GB | 255,000 x 259,000 |
| [2020](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/nalcms-2020-30m/nalcms-2020-30m.json) | 2 | Landsat 8 | 3.85 GB | 255,000 x 259,000 |

Every edition has the same grid (255,000 rows by 259,000 columns) in the same projection, so a pixel of one edition lines up with the same pixel of every other.

<!--
SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet')
WHERE "proj:transform"[1] <> 30 OR "proj:transform"[5] <> -30
   OR round("proj:transform"[3]) <> -4410000
   OR round("proj:transform"[6]) <> 4310000
-->

## Quickstart

Measure the urban and built-up land (class 17) in a 40 km square around Monterrey, Mexico, in every edition. DuckDB reads the item index; rasterio reads only the square's window of each COG.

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

It printed, on 2026-12-25:

```text
2010: urban and built-up 558.8 km2 of 1,599 km2
2015: urban and built-up 585.2 km2 of 1,599 km2
2020: urban and built-up 600.2 km2 of 1,599 km2
```

Differences between editions mix real change with changes of method and input imagery: each country mapped each edition with its own inputs, and the CEC revised them between versions (README, Accuracy and limitations).

## Classes

The 19 classes are the NALCMS level II classes, defined with the FAO Land Cover Classification System. Names and colours are the CEC's English legend (`legend-qgis-en`); each item's `classification:classes` also gives the Spanish and French names from the CEC's attribute table. Every edition's GeoTIFF carries the same colours in its own colour table. Shares are of the classified pixels of each edition.

| Code | Class | Colour | 2010 | 2015 | 2020 |
|---:|---|---|---:|---:|---:|
| 1 | Temperate or sub-polar needleleaf forest | `#003D00` | 18.85% | 18.61% | 17.39% |
| 2 | Sub-polar taiga needleleaf forest | `#949C70` | 1.10% | 1.04% | 1.16% |
| 3 | Tropical or sub-tropical broadleaf evergreen forest | `#006300` | 0.87% | 0.89% | 0.88% |
| 4 | Tropical or sub-tropical broadleaf deciduous forest | `#1EAB05` | 1.03% | 1.06% | 1.02% |
| 5 | Temperate or sub-polar broadleaf deciduous forest | `#148C3D` | 5.21% | 5.29% | 5.33% |
| 6 | Mixed forest | `#5C752B` | 4.34% | 4.33% | 4.26% |
| 7 | Tropical or sub-tropical shrubland | `#B39E2B` | 4.85% | 4.92% | 4.90% |
| 8 | Temperate or sub-polar shrubland | `#B38A33` | 10.88% | 11.02% | 11.40% |
| 9 | Tropical or sub-tropical grassland | `#E8DC5E` | 1.51% | 1.21% | 1.15% |
| 10 | Temperate or sub-polar grassland | `#E1CF8A` | 7.21% | 7.51% | 7.98% |
| 11 | Sub-polar or polar shrubland-lichen-moss | `#9C7554` | 3.15% | 3.15% | 3.29% |
| 12 | Sub-polar or polar grassland-lichen-moss | `#BAD48F` | 3.93% | 3.91% | 3.83% |
| 13 | Sub-polar or polar barren-lichen-moss | `#408A70` | 3.34% | 3.33% | 3.25% |
| 14 | Wetland | `#6BA38A` | 6.23% | 6.27% | 6.31% |
| 15 | Cropland | `#E6AE66` | 12.16% | 12.11% | 12.22% |
| 16 | Barren land | `#A8ABAE` | 3.99% | 3.92% | 4.01% |
| 17 | Urban and built-up | `#DC2126` | 2.52% | 2.61% | 2.66% |
| 18 | Water | `#4C70A3` | 7.66% | 7.67% | 7.82% |
| 19 | Snow and ice | `#FFFAFF` | 1.17% | 1.15% | 1.15% |

Value 0 is outside the mapped area (ocean, Greenland and the rest of the world) and is the nodata value of every COG. The CEC's GeoTIFFs declare another nodata value, which no pixel holds (2010: 127; 2015: 127; 2020: 127); the COGs declare 0 instead. Pixel values are unchanged.

## Accuracy and limitations

- Each country used its own classification method, imagery and ancillary data, and the CEC merged four map sections (Alaska, Canada, the conterminous United States and Mexico). Formal accuracy assessments exist for some sections only; the metadata page (`metadata-html`) gives each section's.
- An edition's year is nominal. 2010 30 m, in the CEC's words: "Canada selected most images from 2010, with a few from 2009 and 2011; the United States primarily used 2011 imagery; and Mexico used all available images from 2010." 2015: "Canada relied mainly on 2015 imagery with some scenes from 2014 and 2016; the United States used mainly 2016 imagery with some scenes from 2015 and 2017; and Mexico used all available RapidEye imagery collected between January and December 2015." 2020 (version 2): "This 30-meter dataset reflects land cover information for 2020 from Mexico and Canada, and 2021 over the conterminous United States and Alaska." Version 1 had 2019 for the conterminous United States.
- Editions are revised: CEC replaced earlier versions with the ones here (see the version column). The CEC's own 30 m change maps (2010-2015, 2015-2020) are separate products, not mirrored here.
- Hawaii is not in the North American files. Greenland, Caribbean islands and Central America south of Mexico are outside the map.
- The CEC's metadata gives the scale: "Intended for continental-scale reference." It lists these applications: "Land cover review and continental- to national-scale mapping"; "Environmental monitoring and change detection over time"; "Spatial analysis and integration with other thematic layers in the North American Environmental Atlas"; "Supporting cross-border environmental cooperation and policy-making among North American nations".

## Provenance

Each edition's zips come from its page in the CEC's [North American Environmental Atlas](https://www.cec.org/north-american-environmental-atlas/). tools/convert.py extracts the North American GeoTIFF, writes the COG (`gdal_translate -of COG`: uint8, the CEC's legend colours, DEFLATE, 512 px blocks, mode overviews, nodata 0, the CEC's projection), then reads both files block by block and stops on any differing pixel. It also checks the pixel count of every class against the CEC's attribute table. The sha256 of every hosted file is in its `file:checksum`; each item links its source zip (`via`). The [source repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover) holds the tools and documents the weekly check for new editions.

GEO BON's STAC API lists a copy of the 2020 30 m map ([cec_land_cover](https://stac.geobon.org/collections/cec_land_cover)). It is not used here: its host sends no CORS headers, so a browser cannot read it, and it has no other editions.

## License and citation

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The CEC's terms of use (`terms-of-use`), for data the CEC authors: "This material is licensed under CC BY 4.0 (...), allowing non-exclusive rights to distribute, remix, adapt, and build upon the material in any medium or format, including for commercial purposes, so long as attribution is given to the creator." GEO BON's STAC lists the same map as CC-0; the CEC's own terms apply.

Cite each edition as its item's `sci:citation` gives it, from the credits on the CEC's metadata page. The newest edition:

> Commission for Environmental Cooperation (CEC). 2024. "North American Environmental Atlas - Land Cover 2020 30m". North American Land Change Monitoring System. Canada Centre for Remote Sensing (CCRS), U.S. Geological Survey (USGS), Comisión Nacional para el Conocimiento y Uso de la Biodiversidad (CONABIO), Comisión Nacional Forestal (CONAFOR), Instituto Nacional de Estadística y Geografía (INEGI). Ed. 2.0, Raster digital data [30-m]. Available at https://www.cec.org/north-american-environmental-atlas/land-cover-30m-2020/
