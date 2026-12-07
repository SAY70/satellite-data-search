# Changelog

## Unreleased (1.1.0)

### Added
- QGIS plugin (`qgis_plugin/`): search, download, overpass forecast and live orbit tracking in a
  dock panel, built on the same core modules as the notebooks and dashboard.
- GitHub Actions CI: the core test suite on Python 3.10 and 3.12, and the plugin tests inside
  QGIS 3.44 and 4.2.

### Changed
- `sat_download`: `geemap` is now optional. Without it (for example inside QGIS), Earth Engine
  images are fetched as GeoTIFFs through `getDownloadURL`.

### Fixed
- `sat_orbit.orbital_forecast` raised `KeyError` when no satellite passed within swath range of
  the AOI during the forecast window; it now returns an empty table with the usual columns.

## 1.0.0 (2026-09-18)

First release: AOI selection, multi-mission search, download, empirical overpass forecast, live
orbit tracker and GitHub sync, as six notebooks and a Streamlit dashboard. Archived on Zenodo
([10.5281/zenodo.22837462](https://doi.org/10.5281/zenodo.22837462)).
