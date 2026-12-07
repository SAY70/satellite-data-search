"""Satellite Data Search: QGIS plugin for the satellite-data-search toolkit."""


def classFactory(iface):  # noqa: N802 (name required by QGIS)
    from .plugin import SatelliteDataSearchPlugin

    return SatelliteDataSearchPlugin(iface)
