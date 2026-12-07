"""Check and install the Python packages the core modules need inside QGIS.

Inside QGIS, ``sys.executable`` is often the QGIS program rather than Python
(``qgis-bin.exe`` on Windows, ``QGIS`` inside the macOS app bundle), so
``[sys.executable, "-m", "pip", ...]`` would start QGIS again instead of pip.
``python_executable()`` finds the interpreter QGIS really runs on, so the
packages are installed into the Python that will import them.

No QGIS imports here, so this module can be tested on its own.
"""
import importlib
import importlib.util
import os
import platform
import shutil
import subprocess
import sys

# (import name, pip requirement, minimum (major, minor) version or None)
REQUIREMENTS = [
    ("ee", "earthengine-api", None),
    ("pandas", "pandas>=2.0", (2, 0)),  # sat_forecast parses times with format="ISO8601"
    ("requests", "requests", None),
    ("skyfield", "skyfield", None),
    ("asf_search", "asf_search", None),
]


def _version_tuple(module_name):
    version = getattr(importlib.import_module(module_name), "__version__", "0")
    parts = []
    for piece in version.split(".")[:2]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 2:
        parts.append(0)
    return tuple(parts)


def missing_requirements(find_spec=importlib.util.find_spec, version_of=_version_tuple):
    """Return the pip requirements that are not installed or are too old."""
    missing = []
    for module_name, requirement, minimum in REQUIREMENTS:
        if find_spec(module_name) is None:
            missing.append(requirement)
        elif minimum is not None and version_of(module_name) < minimum:
            missing.append(requirement)
    return missing


def _looks_like_python(path):
    return os.path.basename(path).lower().startswith("python")


def python_candidates(executable=None, exec_prefix=None, system=None):
    """Interpreter paths to try, most likely first."""
    executable = sys.executable if executable is None else executable
    exec_prefix = sys.exec_prefix if exec_prefix is None else exec_prefix
    system = platform.system() if system is None else system

    candidates = []
    if executable and _looks_like_python(executable):
        candidates.append(executable)
    if system == "Windows":
        # OSGeo4W and the standalone installer: <QGIS>\apps\Python3xx\python.exe
        candidates += [os.path.join(exec_prefix, "python.exe"), os.path.join(exec_prefix, "python3.exe")]
    else:
        candidates += [os.path.join(exec_prefix, "bin", "python3"), os.path.join(exec_prefix, "bin", "python")]
        exe_dir = os.path.dirname(executable) if executable else ""
        if exe_dir:
            # macOS QGIS.app ships Python next to the QGIS binary
            candidates += [os.path.join(exe_dir, "bin", "python3"), os.path.join(exe_dir, "python3")]
    return candidates


def python_executable(executable=None, exec_prefix=None, system=None, isfile=os.path.isfile, which=shutil.which):
    """Path of the Python interpreter QGIS runs on (falls back to PATH, then sys.executable)."""
    system = platform.system() if system is None else system
    for candidate in python_candidates(executable, exec_prefix, system):
        if candidate and isfile(candidate):
            return candidate
    for name in (("python", "python3") if system == "Windows" else ("python3", "python")):
        found = which(name)
        if found:
            return found
    return sys.executable if executable is None else executable


def install_command(requirements, python=None):
    """The pip command that installs `requirements` for the current user."""
    return [python or python_executable(), "-m", "pip", "install", "--user", *requirements]


def install(requirements, python=None, run=subprocess.run):
    """Run pip; returns (returncode, combined output). Never raises on pip failure."""
    kwargs = {"capture_output": True, "text": True}
    if platform.system() == "Windows":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW: no console flashing up
    result = run(install_command(requirements, python), **kwargs)
    return result.returncode, (result.stdout or "") + (result.stderr or "")
