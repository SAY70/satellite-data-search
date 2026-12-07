# Satellite Data Search: QGIS plugin

The toolkit's search, download, overpass forecast and live orbit tracker as a
dock panel in QGIS. It imports the same core modules (`sat_search.py`,
`sat_download.py`, `sat_forecast.py`, `sat_orbit.py`) as the notebooks and the
Streamlit dashboard, so results are identical across all three.

| Tab | What it does |
|---|---|
| **Setup** | Installs the Python packages the core needs (earthengine-api, pandas 2, skyfield, asf_search) into QGIS's own Python, and connects to your Earth Engine project. |
| **Search** | Searches Sentinel-1/2, Landsat 8/9, NISAR, MODIS and Sentinel-6 over a polygon layer (or its selected features) or the current map extent. Footprints are added as a layer styled by sensor, with AOI coverage, cloud cover and every other result column in the attribute table. *Apply filter* re-filters without searching again. |
| **Download** | Downloads the footprints you select. Earth Engine products are clipped to the AOI and added to the map; Sentinel-1, NISAR, HLS and Sentinel-6 come as full files from their archive with a NASA Earthdata login (kept in memory only). |
| **Forecast** | Predicts future acquisitions over the AOI from the gap pattern of recent ones, instead of each mission's nominal repeat cycle. |
| **Orbit** | Live positions and ground tracks from current CelesTrak TLEs, and passes within swath range of the AOI centre. No Earth Engine or login needed. |

Searches, downloads and forecasts run as QGIS background tasks, so QGIS stays
responsive and progress appears in the task manager.

## Install

1. Build the ZIP from the repository root:
   ```bash
   python qgis_plugin/build_plugin.py      # -> dist/satellite_data_search.zip
   ```
2. In QGIS: **Plugins → Manage and Install Plugins → Install from ZIP**, pick the ZIP, and install.
3. Open the panel from the toolbar button or **Web → Satellite Data Search**.
4. On **Setup**, click *Install missing packages* if any are listed, enter your Earth Engine
   (Google Cloud) project ID and click *Connect*. A browser window opens the first time to sign in.

Requires QGIS 3.28 or later. A free [Google Earth Engine](https://code.earthengine.google.com/register)
project is needed for search, download and forecast; downloads from NASA archives need a free
[NASA Earthdata](https://urs.earthdata.nasa.gov/) login.

## Develop and test

Run the plugin straight from a clone: link or copy `qgis_plugin/satellite_data_search` into your
QGIS profile's `python/plugins` folder. Without a bundled `core/` folder it imports the core modules
from the repository root.

The QGIS-side tests need a Python that can import `qgis`:

```bash
QT_QPA_PLATFORM=offscreen python3 -m pytest qgis_plugin/tests
```

CI runs them in the `qgis/qgis` Docker images for QGIS 3.44 and 4.2.
