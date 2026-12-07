"""Build the installable QGIS plugin ZIP.

    python qgis_plugin/build_plugin.py            # -> dist/satellite_data_search.zip

Copies the plugin folder and bundles the core modules it imports
(sat_search, sat_download, sat_forecast, sat_orbit) into ``core/``, so the
plugin and the notebooks/dashboard keep sharing one implementation. Install
the ZIP in QGIS with Plugins > Manage and Install Plugins > Install from ZIP.
"""
import argparse
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
PLUGIN_NAME = "satellite_data_search"
CORE_MODULES = ["sat_search.py", "sat_download.py", "sat_forecast.py", "sat_orbit.py"]
SKIP_DIRS = {"__pycache__", "core"}


def build(out_dir=REPO_ROOT / "dist"):
    plugin_dir = HERE / PLUGIN_NAME
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{PLUGIN_NAME}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(plugin_dir.rglob("*")):
            relative = path.relative_to(plugin_dir)
            if path.is_dir() or SKIP_DIRS.intersection(relative.parts) or path.suffix == ".pyc":
                continue
            zf.write(path, f"{PLUGIN_NAME}/{relative.as_posix()}")
        for name in CORE_MODULES:
            zf.write(REPO_ROOT / name, f"{PLUGIN_NAME}/core/{name}")
        zf.write(REPO_ROOT / "LICENSE", f"{PLUGIN_NAME}/LICENSE")
    return zip_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "dist"))
    print(build(parser.parse_args().out_dir))
