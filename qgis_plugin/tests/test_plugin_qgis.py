"""QGIS-side tests for the plugin: AOI conversion, result layers, the dock, the
plugin lifecycle and the built ZIP. Run inside a QGIS Python environment:

    QT_QPA_PLATFORM=offscreen python -m pytest qgis_plugin/tests

No network or Earth Engine session is needed.
"""
import sys
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest

qgis_core = pytest.importorskip("qgis.core")

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(REPO_ROOT))

APP = start_app()

import pandas as pd  # noqa: E402
from skyfield.api import EarthSatellite, load  # noqa: E402

import sat_forecast  # noqa: E402
import sat_orbit  # noqa: E402
import sat_search  # noqa: E402
from satellite_data_search import classFactory, core_loader, dock, layers  # noqa: E402

ISS_TLE = (
    "1 25544U 98067A   14020.93268519  .00009878  00000-0  18200-3 0  5082",
    "2 25544  51.6498 109.4756 0003572  55.9686 274.8005 15.49815350868473",
)
SQUARE = [[-88.9, 33.4], [-88.7, 33.4], [-88.7, 33.5], [-88.9, 33.5], [-88.9, 33.4]]


def _polygon_layer(crs="EPSG:4326", rings=(SQUARE,)):
    layer = QgsVectorLayer(f"Polygon?crs={crs}", "aoi", "memory")
    features = []
    for ring in rings:
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in ring]]))
        features.append(f)
    layer.dataProvider().addFeatures(features)
    return layer


def _wait_for_tasks(timeout=20):
    manager = QgsApplication.taskManager()
    end = time.time() + timeout
    while manager.countActiveTasks() and time.time() < end:
        APP.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        APP.processEvents()


# ---------------------------------------------------------------- AOI --


def test_aoi_from_layer_is_wgs84_geojson():
    aoi = layers.aoi_from_layer(_polygon_layer())
    assert aoi["type"] == "Polygon"
    xs = [p[0] for p in aoi["coordinates"][0]]
    assert min(xs) == pytest.approx(-88.9) and max(xs) == pytest.approx(-88.7)


def test_aoi_from_projected_layer_is_reprojected():
    """A web-mercator AOI must reach Earth Engine in degrees."""
    ring = [(-9896234.0, 3951117.0), (-9873970.0, 3951117.0), (-9873970.0, 3964457.0), (-9896234.0, 3964457.0)]
    aoi = layers.aoi_from_layer(_polygon_layer("EPSG:3857", rings=([*ring, ring[0]],)))
    lon, lat = aoi["coordinates"][0][0]
    assert -89.0 < lon < -88.6 and 33.3 < lat < 33.6


def test_aoi_selected_only_uses_selection():
    other = [[x + 1.0, y] for x, y in SQUARE]
    layer = _polygon_layer(rings=(SQUARE, other))
    layer.selectByIds([layer.getFeatures().__next__().id()])
    whole = layers.aoi_from_layer(layer)
    selected = layers.aoi_from_layer(layer, selected_only=True)
    assert whole["type"] == "MultiPolygon" and selected["type"] == "Polygon"


def test_aoi_selected_only_with_nothing_selected_explains():
    with pytest.raises(ValueError, match="selected"):
        layers.aoi_from_layer(_polygon_layer(), selected_only=True)


def test_aoi_from_extent():
    aoi = layers.aoi_from_extent(QgsRectangle(-88.9, 33.4, -88.7, 33.5), QgsCoordinateReferenceSystem("EPSG:4326"))
    assert aoi["type"] == "Polygon"
    lat, lon = layers.aoi_centroid(aoi)
    assert lat == pytest.approx(33.45) and lon == pytest.approx(-88.8)


# ------------------------------------------------------------- layers --


def _results():
    df = pd.DataFrame(
        [
            {"product": "Landsat 8 C2 L2 (Surface Reflectance)", "sensor": "Landsat", "id": "LC08_1",
             "date": "2026-06-01 16:30", "resolution_m": 30, "aoi_cov_pct": 100.0, "cloud_pct": 5.0},
            {"product": "Sentinel-1 SLC", "sensor": "Sentinel-1", "id": "S1A_IW_SLC__1SDV_X",
             "date": "2026-06-02T00:00:00Z", "resolution_m": 5, "aoi_cov_pct": 80.0, "cloud_pct": float("nan"),
             "link": "https://datapool.asf.alaska.edu/x.zip"},
            {"product": "NISAR L2 GCOV (Geocoded Covariance)", "sensor": "NISAR", "id": "NISAR_no_footprint",
             "date": "2026-06-03T00:00:00Z", "resolution_m": 20, "aoi_cov_pct": None, "cloud_pct": None},
        ]
    )
    footprints = {
        ("Landsat 8 C2 L2 (Surface Reflectance)", "LC08_1"): {"type": "Polygon", "coordinates": [SQUARE]},
        ("Sentinel-1 SLC", "S1A_IW_SLC__1SDV_X"): {"type": "MultiPolygon", "coordinates": [[SQUARE]]},
    }
    return df, footprints


def test_results_layer_keeps_every_row_and_nulls():
    df, footprints = _results()
    layer = layers.results_layer(df, footprints, "scenes", sat_search.SENSOR_COLORS)
    assert layer.isValid() and layer.featureCount() == 3
    by_id = {f["id"]: f for f in layer.getFeatures()}
    assert by_id["LC08_1"].geometry().isGeosValid()
    assert not by_id["NISAR_no_footprint"].hasGeometry()
    assert by_id["S1A_IW_SLC__1SDV_X"]["cloud_pct"] in (None, qgis_core.NULL)
    assert by_id["LC08_1"]["resolution_m"] == 30
    categories = {c.value() for c in layer.renderer().categories()}
    assert categories == {"Landsat", "Sentinel-1", "NISAR"}


def test_results_layer_of_empty_search():
    layer = layers.results_layer(pd.DataFrame(), {}, "none", sat_search.SENSOR_COLORS)
    assert layer.isValid() and layer.featureCount() == 0


def test_selected_rows_maps_back_to_dataframe():
    df, footprints = _results()
    layer = layers.results_layer(df, footprints, "scenes", sat_search.SENSOR_COLORS)
    ids = [f.id() for f in layer.getFeatures() if f["id"] == "LC08_1"]
    layer.selectByIds(ids)
    rows = layers.selected_rows(layer, df)
    assert list(rows["id"]) == ["LC08_1"]


def test_orbit_layers_from_real_propagation():
    ts = load.timescale()
    satellites = {"SENTINEL-2A": EarthSatellite(*ISS_TLE, "ISS", ts)}
    t0 = ts.utc(2014, 1, 21)
    snapshot_time, snapshot = sat_orbit.snapshot(satellites, ts, 33.45, -88.8)
    tracks = {name: sat_orbit.ground_track(sat, ts, t0) for name, sat in satellites.items()}

    points = layers.positions_layer(snapshot, "positions", sat_orbit.PLATFORM_COLORS)
    lines = layers.tracks_layer(tracks, "tracks", sat_orbit.PLATFORM_COLORS)

    assert points.featureCount() == 1 and lines.featureCount() == 1
    track = next(lines.getFeatures()).geometry()
    assert track.isGeosValid() and track.length() > 100  # degrees of ground track over two hours


# --------------------------------------------------------------- dock --


def test_sensor_list_matches_core():
    assert dock.SENSORS == list(sat_search.SENSOR_PRODUCTS)


def test_core_loader_finds_repo_modules():
    assert Path(core_loader.core_dir()) == REPO_ROOT
    assert core_loader.load("sat_search") is sat_search


def test_dock_builds_and_fills_forecast_table():
    widget = dock.SatelliteSearchDock(get_iface())
    assert [widget.tabs.tabText(i) for i in range(widget.tabs.count())] == [
        "Setup", "Search", "Download", "Forecast", "Orbit"
    ]
    assert widget.selected_sensors() == ["Sentinel-2", "Sentinel-1", "Landsat", "NISAR", "MODIS"]

    history = pd.DataFrame(
        [{"platform": "LANDSAT_8", "id": f"s{d}", "time": datetime(2026, 1, d)} for d in (1, 9, 17, 25)]
    )
    forecast = sat_forecast.build_forecast(history, date(2026, 1, 25), horizon_days=30)
    dock.fill_table(widget.forecast_table, forecast)
    assert widget.forecast_table.rowCount() == 3
    assert widget.forecast_table.horizontalHeaderItem(0).text() == "platform"


def test_background_task_delivers_dataframes_and_empty_results():
    """QgsTask.fromFunction drops falsy results; the dock must still deliver them."""
    widget = dock.SatelliteSearchDock(get_iface())
    received = []
    widget._run("empty frame", lambda task: pd.DataFrame(), received.append)
    widget._run("empty list", lambda task: [], received.append)
    _wait_for_tasks()
    assert len(received) == 2
    kinds = sorted(type(r).__name__ for r in received)
    assert kinds == ["DataFrame", "list"]


def test_background_task_failure_is_logged():
    widget = dock.SatelliteSearchDock(get_iface())

    def boom(task):
        raise RuntimeError("no network")

    widget._run("Failing step", boom, lambda r: None)
    _wait_for_tasks()
    assert "Failing step failed: no network" in widget.log_box.toPlainText()


def test_search_without_earth_engine_points_to_setup(monkeypatch):
    widget = dock.SatelliteSearchDock(get_iface())
    monkeypatch.setattr(dock.deps, "missing_requirements", lambda: [])
    widget.tabs.setCurrentIndex(1)
    widget.run_search()
    assert widget.tabs.currentIndex() == 0
    assert "Connect to Earth Engine" in widget.log_box.toPlainText()


# ------------------------------------------------------------- plugin --


def test_plugin_lifecycle():
    iface = get_iface()
    plugin = classFactory(iface)
    plugin.initGui()
    plugin.toggle_dock(True)
    assert plugin.dock is not None
    plugin.unload()
    assert plugin.dock is None and plugin.action is None


def test_built_zip_contains_plugin_and_core(tmp_path):
    sys.path.insert(0, str(HERE.parent))
    import build_plugin

    zip_path = build_plugin.build(tmp_path)
    names = set(zipfile.ZipFile(zip_path).namelist())
    for required in ["metadata.txt", "__init__.py", "icon.svg", "LICENSE", "core/sat_search.py", "core/sat_orbit.py"]:
        assert f"satellite_data_search/{required}" in names
    assert not any("__pycache__" in n or "/tests/" in n for n in names)

    zipfile.ZipFile(zip_path).extractall(tmp_path / "plugins")
    bundled = tmp_path / "plugins" / "satellite_data_search"
    assert Path(core_loader.core_dir(str(bundled))) == bundled / "core"
