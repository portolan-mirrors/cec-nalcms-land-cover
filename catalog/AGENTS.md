# CEC North American Land Cover (NALCMS): agent guide

Two collections of the same 19-class legend: `land-cover-30m` (Landsat) and `land-cover-250m` (MODIS). Start with a collection's index, `https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/items.parquet` (stac-geoparquet, one row per edition), and its guide, [land-cover-30m/AGENTS.md](land-cover-30m/AGENTS.md).

- Raster, not vector: join by location. Reproject your geometry to the raster's Lambert azimuthal equal-area CRS (`proj:wkt2`) and read the window it covers.
- Class codes mean the same in every edition and both resolutions; the dictionary is `item_assets.data.classification:classes`.
- Do not mix resolutions in one change analysis: the 30 m and 250 m maps come from different sensors and methods.
- License CC BY 4.0: cite the CEC (`sci:citation`).
