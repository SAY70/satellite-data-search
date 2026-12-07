"""Find and import the toolkit's core modules (sat_search, sat_forecast, ...).

The plugin does not reimplement search, download, forecasting or orbit
propagation. It imports the same modules the notebooks and the Streamlit app
use, so there is still one implementation of each step. In the packaged
plugin they are bundled in ``core/`` by ``qgis_plugin/build_plugin.py``; when
the plugin is run straight from a clone of the repository they are found in
the repository root, two folders up.
"""
import importlib
import os
import sys

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_MODULES = ("sat_search", "sat_download", "sat_forecast", "sat_orbit")


def core_dir(plugin_dir=PLUGIN_DIR):
    """Return the folder that holds sat_search.py, or None if it can't be found."""
    bundled = os.path.join(plugin_dir, "core")
    if os.path.isfile(os.path.join(bundled, "sat_search.py")):
        return bundled
    repo_root = os.path.dirname(os.path.dirname(plugin_dir))
    if os.path.isfile(os.path.join(repo_root, "sat_search.py")):
        return repo_root
    return None


def load(name):
    """Import one of CORE_MODULES, adding its folder to sys.path the first time."""
    if name not in CORE_MODULES:
        raise ValueError(f"Unknown core module: {name}")
    path = core_dir()
    if path is None:
        raise ImportError(
            "Could not find the satellite-data-search core modules. Install the plugin "
            "from the release ZIP, or run it from a clone of the repository."
        )
    if path not in sys.path:
        sys.path.append(path)
    return importlib.import_module(name)
