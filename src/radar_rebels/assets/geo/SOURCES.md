# Offline geography sources

Natural Earth (https://www.naturalearthdata.com), public domain. Release `v5.1.2`
(github.com/nvkelso/natural-earth-vector). Pinned by SHA-256 in `tools/build_geo.py`.

| Output | Natural Earth file | Processing |
|---|---|---|
| `countries.geojson` | `ne_10m_admin_0_countries` | clipped to lon 2.5-32.5 / lat 43.0-60.5, simplified 0.006 deg, 3 decimals |
| `germany_states.geojson` | `ne_10m_admin_1_states_provinces_lines` | German (`DEU`) state boundary lines only, same processing |
| `rivers.geojson` | `ne_10m_rivers_lake_centerlines` | major rivers only (Rhine, Elbe, Oder, Vistula, Neman, Daugava, Narva, Danube and its delta arms, Dniester, Prut and others) |
| `lakes.geojson` | `ne_10m_lakes` | lakes larger than 0.003 square degrees in the clip box |

Rebuild (shapely is a build-time tool only, not a runtime dependency):

    uv run --no-project --with shapely==2.2.0 python tools/build_geo.py
    # or from pre-downloaded files:
    uv run --no-project --with shapely==2.2.0 python tools/build_geo.py --source DIR

The box covers Germany, Poland, Kaliningrad, the Baltic states, western Russia, Belarus, Ukraine, Moldova, Romania and neighbours.

The app reads these files only; it never contacts a tile or map server.
