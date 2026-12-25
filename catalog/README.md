# CEC North American Land Cover (NALCMS)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/catalog.json) · [Source repository](https://github.com/portolan-mirrors/cec-nalcms-land-cover) · [Report a problem](https://github.com/portolan-mirrors/cec-nalcms-land-cover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/cec-nalcms-land-cover)

NALCMS is a land cover map of Canada, the United States and Mexico made jointly by the three countries in one shared 19-class legend. The national mapping agencies (Canada's CCRS, the USGS, and Mexico's CONABIO, CONAFOR and INEGI) each map their country, and the Commission for Environmental Cooperation (CEC) merges the maps and publishes them in its [North American Environmental Atlas](https://www.cec.org/north-american-environmental-atlas/). The CEC offers each edition as a zip. This catalog holds every North American edition as a cloud-optimized GeoTIFF that GDAL, rasterio or a browser can read by range.

| Collection | Contents | Docs |
|---|---|---|
| [North American Land Cover, 30 m (Landsat)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-30m/collection.json) | 3 editions: 2010, 2015, 2020 | [README](land-cover-30m/README.md) · [AGENTS](land-cover-30m/AGENTS.md) |
| [North American Land Cover, 250 m (MODIS)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/cec-nalcms-land-cover/land-cover-250m/collection.json) | 2 editions: 2005, 2010 | [README](land-cover-250m/README.md) · [AGENTS](land-cover-250m/AGENTS.md) |

No 30 m map exists for 2005: the CEC's 2005 map is the 250 m MODIS one, in the second collection with its 2010 sibling.

License: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), per the CEC's terms of use. Each item's `sci:citation` gives the CEC's credit line. The collection READMEs have the class table, accuracy notes and provenance; the agent guide is [AGENTS.md](AGENTS.md).

The mirror is maintained in [portolan-mirrors/cec-nalcms-land-cover](https://github.com/portolan-mirrors/cec-nalcms-land-cover), which checks the CEC's atlas every week for new editions and versions. Contact: nissim@radiant.earth.
