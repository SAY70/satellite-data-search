"""Tests for the core changes made for the QGIS plugin, and its dependency helper.

No QGIS, network or Earth Engine session needed. The plugin's QGIS-side tests
live in qgis_plugin/tests and run inside QGIS.
"""

import os
import sys
from pathlib import Path

import pandas as pd
import pytest
from skyfield.api import EarthSatellite, load

import sat_download
import sat_orbit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qgis_plugin"))
from satellite_data_search import deps  # noqa: E402  (pure Python, no QGIS imports)

# ISS TLE from the skyfield documentation; any valid TLE works for these tests.
ISS_TLE = (
    "1 25544U 98067A   14020.93268519  .00009878  00000-0  18200-3 0  5082",
    "2 25544  51.6498 109.4756 0003572  55.9686 274.8005 15.49815350868473",
)


# ------------------------------------------------------ EE image export --


class _FakeImage:
    def __init__(self):
        self.params = None

    def getDownloadURL(self, params):  # noqa: N802 (Earth Engine API name)
        self.params = params
        return "https://earthengine.example/download"


class _FakeResponse:
    def __init__(self, chunks, fail=False):
        self.chunks, self.fail = chunks, fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.fail:
            raise RuntimeError("HTTP 400")

    def iter_content(self, chunk_size):
        yield from self.chunks


def test_export_without_geemap_downloads_geotiff(tmp_path, monkeypatch):
    """Inside QGIS there is no geemap; the image must still arrive as one GeoTIFF."""
    monkeypatch.setattr(sat_download, "geemap", None)
    monkeypatch.setattr(sat_download.requests, "get", lambda url, **kw: _FakeResponse([b"II*\x00", b"data"]))
    img, out = _FakeImage(), tmp_path / "scene.tif"

    sat_download._export_ee_image(img, out, 10, "REGION")

    assert out.read_bytes() == b"II*\x00data"
    assert img.params == {"scale": 10, "region": "REGION", "format": "GEO_TIFF", "filePerBand": False}
    assert not (tmp_path / "scene.tif.part").exists()


def test_failed_export_leaves_no_partial_file(tmp_path, monkeypatch):
    """A half-written .tif would be skipped as 'already downloaded' next time."""
    monkeypatch.setattr(sat_download, "geemap", None)
    monkeypatch.setattr(sat_download.requests, "get", lambda url, **kw: _FakeResponse([], fail=True))
    out = tmp_path / "scene.tif"

    with pytest.raises(RuntimeError):
        sat_download._export_ee_image(_FakeImage(), out, 10, "REGION")
    assert list(tmp_path.iterdir()) == []


def test_export_uses_geemap_when_installed(tmp_path, monkeypatch):
    calls = []

    class _Geemap:
        @staticmethod
        def ee_export_image(img, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(sat_download, "geemap", _Geemap)
    sat_download._export_ee_image(_FakeImage(), tmp_path / "a.tif", 30, "REGION")
    assert calls == [{"filename": str(tmp_path / "a.tif"), "scale": 30, "region": "REGION", "file_per_band": False}]


# ------------------------------------------------------ orbit forecast --


def test_orbital_forecast_with_no_pass_returns_empty_frame_with_columns():
    """An AOI the satellite never reaches used to raise KeyError in sort_values."""
    ts = load.timescale()
    satellites = {"LANDSAT 8": EarthSatellite(*ISS_TLE, "ISS", ts)}  # 51.6 deg inclination
    t0 = ts.utc(2014, 1, 21)

    out = sat_orbit.orbital_forecast(satellites, ts, t0, aoi_lat=89.0, aoi_lon=0.0, forecast_days=1)

    assert out.empty
    assert list(out.columns) == sat_orbit.PASS_COLUMNS


def test_orbital_forecast_columns_match_pass_columns():
    ts = load.timescale()
    satellites = {"SENTINEL-2A": EarthSatellite(*ISS_TLE, "ISS", ts)}
    t0 = ts.utc(2014, 1, 21)

    out = sat_orbit.orbital_forecast(satellites, ts, t0, aoi_lat=0.0, aoi_lon=0.0, forecast_days=3)

    assert not out.empty
    assert list(out.columns) == sat_orbit.PASS_COLUMNS
    assert (out["closest_approach_km"] < out["swath_half_width_km"]).all()


# ------------------------------------------------- plugin dependencies --


def _resolve(exe, prefix, system, existing, path=None):
    path = path or {}
    return deps.python_executable(
        executable=exe, exec_prefix=prefix, system=system, isfile=lambda p: p in existing, which=path.get
    )


def test_python_executable_windows_qgis_bin():
    """In QGIS on Windows sys.executable is qgis-bin.exe; pip must run with python.exe."""
    exe = r"C:\Program Files\QGIS 3.36.1\bin\qgis-bin.exe"
    prefix = r"C:\Program Files\QGIS 3.36.1\apps\Python39"
    python = os.path.join(prefix, "python.exe")
    assert _resolve(exe, prefix, "Windows", {exe, python}) == python


def test_python_executable_macos_bundle():
    exe = "/Applications/QGIS.app/Contents/MacOS/QGIS"
    python = "/Applications/QGIS.app/Contents/MacOS/bin/python3"
    assert _resolve(exe, "/nowhere", "Darwin", {exe, python}) == python


def test_python_executable_keeps_a_real_python():
    assert _resolve("/usr/bin/python3", "/usr", "Linux", {"/usr/bin/python3"}) == "/usr/bin/python3"


def test_install_command_targets_user_site():
    cmd = deps.install_command(["skyfield"], python="/x/python")
    assert cmd == ["/x/python", "-m", "pip", "install", "--user", "skyfield"]


def test_missing_requirements_flags_absent_and_old_packages():
    present = {"ee", "pandas", "requests", "skyfield"}
    versions = {"pandas": (1, 5)}
    missing = deps.missing_requirements(
        find_spec=lambda name: object() if name in present else None,
        version_of=lambda name: versions.get(name, (9, 9)),
    )
    assert missing == ["pandas>=2.0", "asf_search"]


def test_install_reports_pip_failure_without_raising():
    class _Result:
        returncode, stdout, stderr = 1, "", "ERROR: no matching distribution"

    code, output = deps.install(["nope"], python="/x/python", run=lambda cmd, **kw: _Result())
    assert code == 1 and "no matching distribution" in output
