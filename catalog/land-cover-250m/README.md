# North American Land Cover, 250 m (MODIS)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/collection.json) · [Source repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover) · [Report a problem](https://github.com/portolan-mirrors/cec-nalcms-land-cover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/cec-nalcms-land-cover)

The Commission for Environmental Cooperation (CEC) and its partners in the [North American Land Change Monitoring System](https://www.cec.org/north-american-land-change-monitoring-system/) (NALCMS) map land cover across Canada, the United States and Mexico in one legend of 19 classes. Each country maps itself (Canada's CCRS; the USGS; Mexico's CONABIO, CONAFOR and INEGI) and the CEC merges the national maps into one continental map. In the CEC's words: "This map of North American land cover at a spatial resolution of 250 meters provides a harmonized view of the physical cover of Earth's surface across the continent based on 2010 Moderate Resolution Imaging Spectroradiometer (MODIS) satellite imagery."

This collection holds the two 250 m editions, 2005 to 2010, each a single North American cloud-optimized GeoTIFF converted from the CEC's atlas download. The 30 m editions are the sibling collection [North American Land Cover, 30 m (Landsat)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/collection.json). The agent guide is [AGENTS.md](AGENTS.md).

<!--
SELECT "nalcms:year" FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet')
WHERE "nalcms:year" NOT IN (2005, 2010)
UNION ALL
SELECT "nalcms:year" FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet') GROUP BY 1 HAVING count(*) > 1
UNION ALL
SELECT 0 FROM (SELECT count(*) AS n FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet')) WHERE n <> 2
-->

## What is in each item

| Asset | What it is |
|---|---|
| `data` | The class codes: one uint8 band, the CEC's colour table embedded, nodata 0, 250 m, in the CEC's Lambert azimuthal equal-area projection |
| `overview` | A Web Mercator RGBA picture at zoom 8 for maps |
| `web` | The newest edition only: the class codes in Web Mercator at zoom 10 (148 m on the ground at the map's southern edge and finer to the north, so finer than the 250 m pixels everywhere), which the style draws above zoom 8 |
| `metadata-html`, `citation`, `terms-of-use`, `class-definitions*`, `legend-qgis-*`, `legend-arcgis-*`, `map-pdf` | The CEC's documents from the edition's zips, copied unchanged |

| Edition | Version | Source imagery | COG size | Grid (rows x columns) |
|---|---:|---|---:|---|
| [2005](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/nalcms-2005-250m/nalcms-2005-250m.json) | 3 | MODIS | 0.07 GB | 35,000 x 37,000 |
| [2010](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/nalcms-2010-250m/nalcms-2010-250m.json) | 2 | MODIS | 0.07 GB | 35,000 x 37,000 |

Every edition has the same grid (35,000 rows by 37,000 columns) in the same projection, so a pixel of one edition lines up with the same pixel of every other.

<!--
SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet')
WHERE "proj:transform"[1] <> 250 OR "proj:transform"[5] <> -250
   OR round("proj:transform"[3]) <> -4418000
   OR round("proj:transform"[6]) <> 4876500
-->

## Quickstart

Measure the urban and built-up land (class 17) in a 40 km square around Monterrey, Mexico, in every edition. DuckDB reads the item index; rasterio reads only the square's window of each COG.

```python
import duckdb
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

items = "https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/items.parquet"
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
    urban = (codes == 17).sum() * 62500 / 1e6
    print(f"{year}: urban and built-up {urban:,.1f} km2 of {codes.size * 62500 / 1e6:,.0f} km2")
```

It printed, on 2026-12-25:

```text
2005: urban and built-up 541.2 km2 of 1,600 km2
2010: urban and built-up 571.5 km2 of 1,600 km2
```

The CEC made the 2010 map by updating the 2005 one where each country detected change: "This 2010 data set was produced by updating the 2005 data to show land cover changes as determined from more recent data." A difference between the editions is that mapped change, with each country's own method and error: for Mexico's change mask the CEC reports "the overall accuracy was 80 percent, with a commission error rate of 20 percent and a omission error rate of 50 percent". See Accuracy and limitations.

## Classes

The 19 classes are the NALCMS level II classes, defined with the FAO Land Cover Classification System. Names and colours are the CEC's English legend (`legend-qgis-en`); each item's `classification:classes` also gives the Spanish and French names from the CEC's attribute table. The 2005 GeoTIFF has no colour table of its own; the 2010 GeoTIFF's colour table differs from the legend by one level in 15 classes. The COGs carry the legend's colours. Shares are of the classified pixels of each edition.

| Code | Class | Colour | 2005 | 2010 |
|---:|---|---|---:|---:|
| 1 | Temperate or sub-polar needleleaf forest | `#003D00` | 15.05% | 14.69% |
| 2 | Sub-polar taiga needleleaf forest | `#949C70` | 2.45% | 2.43% |
| 3 | Tropical or sub-tropical broadleaf evergreen forest | `#006300` | 0.73% | 0.73% |
| 4 | Tropical or sub-tropical broadleaf deciduous forest | `#1EAB05` | 0.76% | 0.76% |
| 5 | Temperate or sub-polar broadleaf deciduous forest | `#148C3D` | 7.59% | 7.70% |
| 6 | Mixed forest | `#5C752B` | 6.50% | 6.50% |
| 7 | Tropical or sub-tropical shrubland | `#B39E2B` | 4.50% | 4.50% |
| 8 | Temperate or sub-polar shrubland | `#B38A33` | 12.27% | 12.38% |
| 9 | Tropical or sub-tropical grassland | `#E8DC5E` | 0.16% | 0.16% |
| 10 | Temperate or sub-polar grassland | `#E1CF8A` | 7.66% | 7.85% |
| 11 | Sub-polar or polar shrubland-lichen-moss | `#9C7554` | 2.03% | 2.03% |
| 12 | Sub-polar or polar grassland-lichen-moss | `#BAD48F` | 5.81% | 5.82% |
| 13 | Sub-polar or polar barren-lichen-moss | `#408A70` | 2.89% | 2.89% |
| 14 | Wetland | `#6BA38A` | 3.52% | 3.49% |
| 15 | Cropland | `#E6AE66` | 13.82% | 13.80% |
| 16 | Barren land | `#A8ABAE` | 5.58% | 5.59% |
| 17 | Urban and built-up | `#DC2126` | 1.12% | 1.12% |
| 18 | Water | `#4C70A3` | 6.10% | 6.11% |
| 19 | Snow and ice | `#FFFAFF` | 1.45% | 1.45% |

Value 0 is outside the mapped area (ocean, Greenland and the rest of the world) and is the nodata value of every COG. The CEC's GeoTIFFs declare another nodata value, which no pixel holds (2005: 128; 2010: -128); the COGs declare 0 instead. Pixel values are unchanged.

## Accuracy and limitations

- Each country used its own classification method, imagery and ancillary data, and the CEC merged the three national maps. Formal accuracy assessments exist for some sections only; the metadata page (`metadata-html`) gives each section's.
- An edition's year is nominal. The 2005 250 m map uses 2005 MODIS imagery. 2010 250 m: "The 2010 data show a change in classification for approximately 1 percent of the land surface" (relative to 2005).
- Editions are revised: CEC replaced earlier versions with the ones here (see the version column).
- Hawaii is not in the North American files (the CEC's 250 m zips carry a separate Hawaii GeoTIFF, not mirrored). Greenland, Caribbean islands and Central America south of Mexico are outside the map.
- The CEC's metadata gives the scale: "Intended for continental-scale reference." It lists these applications: "Land cover review and continental- to national-scale mapping"; "Environmental monitoring and change detection over time"; "Spatial analysis and integration with other thematic layers in the North American Environmental Atlas"; "Supporting cross-border environmental cooperation and policy-making among North American nations".

## Provenance

Each edition's zips come from its page in the CEC's [North American Environmental Atlas](https://www.cec.org/north-american-environmental-atlas/). tools/convert.py extracts the North American GeoTIFF, writes the COG (`gdal_translate -of COG`: uint8, the CEC's legend colours, DEFLATE, 512 px blocks, mode overviews, nodata 0, the CEC's projection), then reads both files block by block and stops on any differing pixel. It also checks the pixel count of every class against the CEC's attribute table. The sha256 of every hosted file is in its `file:checksum`; each item links its source zip (`via`). The [source repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover) holds the tools and documents the weekly check for new editions.

GEO BON's STAC API lists a copy of the 2020 30 m map ([cec_land_cover](https://stac.geobon.org/collections/cec_land_cover)). It is not used here: its host sends no CORS headers, so a browser cannot read it, and it has no other editions.

## License and citation

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The CEC's terms of use (`terms-of-use`), for data the CEC authors: "This material is licensed under CC BY 4.0 (...), allowing non-exclusive rights to distribute, remix, adapt, and build upon the material in any medium or format, including for commercial purposes, so long as attribution is given to the creator." GEO BON's STAC lists the same map as CC-0; the CEC's own terms apply.

Cite each edition as its item's `sci:citation` gives it, from the credits on the CEC's metadata page. The newest edition:

> Commission for Environmental Cooperation (CEC). 2013. "North American Environmental Atlas - Land Cover 2010 250m". North American Land Change Monitoring System. Canada Centre for Remote Sensing (CCRS), U.S. Geological Survey (USGS), Comisión Nacional para el Conocimiento y Uso de la Biodiversidad (CONABIO), Comisión Nacional Forestal (CONAFOR), Instituto Nacional de Estadística y Geografía (INEGI). Ed. 2.0, Raster digital data [250-m]. Available at https://www.cec.org/north-american-environmental-atlas/land-cover-2010-modis-250m/
