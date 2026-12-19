# City boundaries

Municipality polygons from swisstopo's swissBOUNDARIES3D (WGS84), one file per municipality,
named by its BFS number. Source: swisstopo, open use with the source named. Fetched on 15/12/2026 (Basel and the country on 19/12/2026;
the 2026 edition) by `tools/fetch_boundaries.py`; a run never needs the network.

| File | Municipality |
| --- | --- |
| `country-ch.geojson` | Switzerland, simplified to about 500 m |
| `municipality-261.geojson` | Zürich |
| `municipality-2701.geojson` | Basel |
| `municipality-351.geojson` | Bern |
| `municipality-581.geojson` | Interlaken |
| `municipality-5586.geojson` | Lausanne |
| `municipality-6621.geojson` | Genève |

`cities.toml` says which of them make up each city.
