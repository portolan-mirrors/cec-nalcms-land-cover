# CEC North American Land Cover (NALCMS): agent guide

Two collections of the same 19-class legend: [land-cover-30m](land-cover-30m/AGENTS.md) (Landsat) and [land-cover-250m](land-cover-250m/AGENTS.md) (MODIS). Each has an item index, `https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/<collection>/items.parquet` (stac-geoparquet, one row per edition).

- Raster, not vector: join by location. Reproject your geometry to the raster's Lambert azimuthal equal-area CRS (`proj:wkt2`) rather than the raster to lon/lat: warping a class map resamples it.
- Values are uint8 class codes 1-19, the same in every edition and both resolutions; 0 is outside the map and is nodata. The dictionary is `item_assets.data.classification:classes` in each collection.json.
- Within a collection every edition shares one grid, so one window reads the same pixels in each edition.
- `overview` and `web` assets are Web Mercator pictures and resampled codes for maps. Count pixels only in `data`.
- Do not mix resolutions in one change analysis: the 30 m and 250 m maps come from different sensors and methods.
- Hrefs in `items.parquet` are absolute HTTPS URLs on data.source.coop; those in the item and collection JSON are relative to the file. data.source.coop serves byte ranges and CORS, and no credentials are needed.
- Cite each edition with its `sci:citation`.
- Freshness: each item links its CEC zip (`via`) and records its `Last-Modified` (`nalcms:source_updated`); a weekly job checks for new editions ([repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover)).
