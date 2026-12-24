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

## Cantons

`canton-<abbreviation>.geojson`, one file per canton (26), from swissBOUNDARIES3D, simplified to about
200 m (Douglas-Peucker), with `number`, `ak` (abbreviation) and `name` as properties. Fetched on 19/12/2026
by `tools/fetch_boundaries.py cantons`. Used to give every station and place a canton, and to weight the
inequality measure of Sprint 08 by land area. At 200 m a station on a cantonal line can be given the
neighbour; a station in no canton polygon but inside the country polygon is given the nearest canton.

## Municipalities of the country

`municipalities-ch.geojson`: every current municipality (2,098 of the 2027 edition) in one
FeatureCollection, from swissBOUNDARIES3D, simplified to about 200 m like the cantons, with `bfs`, `name`,
`canton`, `area_ha` and `year` as properties. Source: swisstopo, open use with the source named (the same
terms as the cantons and the cities above). Fetched on 20/12/2026 by `tools/fetch_boundaries.py municipalities`,
which asks the API for each BFS number in turn, because the search endpoint stops at 201 results and
returns earlier editions too. Used to give each station a municipality (`access_geo.locate_municipality`);
a station in no polygon but inside the country polygon is given the nearest municipality.
