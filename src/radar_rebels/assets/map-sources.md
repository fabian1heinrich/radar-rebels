# Offline regional geography

The four 800 × 480 SVG maps in [regions](regions/) cover Germany, the Kaliningrad exclave and its neighbours, Romania, and the eastern Baltic states bordering Russia. The application reads the finished assets from its package. Each map uses a north-up equirectangular projection with longitude scaled at the region’s central latitude. The scale bar is approximate at that latitude. Country labels and geographic boundaries are part of the backdrops. The interface draws fictional exercise symbols separately.

The backdrops use the countries, lakes and river centerlines from Natural Earth’s 1∶10 million collection at release v5.1.2. Boundaries represent that edition of the dataset. Natural Earth publishes these layers in the public domain. [Country outlines](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_10m_admin_0_countries.geojson) · [Lakes](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_10m_lakes.geojson) · [Rivers](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_10m_rivers_lake_centerlines.geojson) · [Natural Earth terms](https://www.naturalearthdata.com/about/terms-of-use/)

## Rebuild the regional maps

To recreate the bundled SVGs on a development machine, place those three GeoJSON files in a local directory. From the repository root, run the following with Shapely 2.2.0. The generator verifies each source file’s SHA-256 digest before it renders the four assets.

```sh
uv run --no-project --with shapely==2.2.0 python tools/build_region_maps.py /path/to/geojson
```

## Original Germany illustration

The app includes the finished map as a local vector asset. It uses an equidistant cylindrical projection with a north-up orientation. The scale bar represents approximately 100 km at its latitude. Four map markers identify fictional exercise desks at illustrative regional centers. Their positions are independent of the classroom records.

- National outlines, German state boundaries and rivers are clipped and simplified from the Natural Earth 1∶50m countries, 1∶10m admin-1 boundary lines and 1∶10m river centerlines in release 5.1.2. Natural Earth places its data in the public domain. [Vector source](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson) · [Terms of use](https://www.naturalearthdata.com/about/terms-of-use/)
- The terrain and bathymetric contours are derived from the N60E000 and N60E015 ice-surface elevation tiles of the NOAA National Centers for Environmental Information *ETOPO 2022 15 Arc-Second Global Relief Model*. The elevation field was resampled and smoothed to suit the size of the display. The dataset was accessed on 27 November 2026 and has a CC0-1.0 license. [Dataset and citation](https://doi.org/10.25921/fd45-gt74) · [Metadata](https://www.ncei.noaa.gov/metadata/geoportal/rest/metadata/item/gov.noaa.ngdc.mgg.dem%3Aetopo_2022/html)
