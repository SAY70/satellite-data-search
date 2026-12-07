"""Convert between QGIS layers and the GeoJSON / DataFrame shapes the core uses.

The core modules work in EPSG:4326 GeoJSON (the AOI) and return pandas
DataFrames plus a footprints dict keyed by (product, id). These helpers turn an
AOI drawn or loaded in QGIS into that GeoJSON, and turn results back into
styled memory layers.
"""
import json
import math
from datetime import date, datetime

from osgeo import ogr
from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsFillSymbol,
    QgsGeometry,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPointXY,
    QgsProject,
    QgsRendererCategory,
    QgsVectorLayer,
)

try:  # Qt5
    from qgis.PyQt.QtCore import QVariant

    _DOUBLE, _LONG, _STRING = QVariant.Double, QVariant.LongLong, QVariant.String
except AttributeError:  # Qt6 builds of QGIS
    from qgis.PyQt.QtCore import QMetaType

    _DOUBLE, _LONG, _STRING = QMetaType.Type.Double, QMetaType.Type.LongLong, QMetaType.Type.QString

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


# ------------------------------------------------------------------ AOI --


def _to_wgs84(geometry, source_crs):
    geometry = QgsGeometry(geometry)
    if source_crs.isValid() and source_crs != WGS84:
        geometry.transform(QgsCoordinateTransform(source_crs, WGS84, QgsProject.instance()))
    return geometry


def _polygon_geojson(geometry):
    geojson = None if geometry.isEmpty() else json.loads(geometry.asJson(8))
    if not geojson or geojson.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("The AOI must be a polygon. Pick a polygon layer or use the map extent.")
    return geojson


def aoi_from_layer(layer, selected_only=False):
    """Dissolve a polygon layer's features (or only the selected ones) into one EPSG:4326 GeoJSON geometry."""
    if layer is None:
        raise ValueError("Choose a polygon layer for the AOI.")
    features = layer.selectedFeatures() if selected_only else list(layer.getFeatures())
    geometries = [QgsGeometry(f.geometry()) for f in features if f.hasGeometry()]
    if not geometries:
        raise ValueError(
            "The AOI layer has no selected features." if selected_only else "The AOI layer has no features."
        )
    return _polygon_geojson(_to_wgs84(QgsGeometry.unaryUnion(geometries), layer.crs()))


def aoi_from_extent(extent, crs):
    """The current map extent as an EPSG:4326 GeoJSON polygon."""
    return _polygon_geojson(_to_wgs84(QgsGeometry.fromRect(extent), crs))


def aoi_centroid(aoi_geojson):
    """(lat, lon) of the AOI centroid, for the orbit tracker."""
    point = geometry_from_geojson(aoi_geojson).centroid().asPoint()
    return point.y(), point.x()


def geometry_from_geojson(geojson):
    ogr_geometry = ogr.CreateGeometryFromJson(json.dumps(geojson))
    if ogr_geometry is None:
        return QgsGeometry()
    return QgsGeometry.fromWkt(ogr_geometry.ExportToWkt())


# --------------------------------------------------------------- fields --


def _is_missing(value):
    if value is None:
        return True
    try:
        return isinstance(value, float) and math.isnan(value)
    except TypeError:
        return False


def _field_type(series):
    kind = series.dtype.kind
    if kind == "f":
        return _DOUBLE
    if kind in "iu":
        return _LONG
    if kind == "b":
        return _LONG
    non_null = [v for v in series.tolist() if not _is_missing(v)]
    if non_null and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        return _DOUBLE
    return _STRING


def _python_value(value, field_type):
    if _is_missing(value):
        return None
    if hasattr(value, "item"):  # numpy scalar
        value = value.item()
    if field_type == _STRING:
        if isinstance(value, (datetime, date)):
            return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
        return str(value)
    if field_type == _LONG:
        return int(value)
    return float(value)


def _memory_layer(geometry_type, name, df):
    layer = QgsVectorLayer(f"{geometry_type}?crs=EPSG:4326", name, "memory")
    types = {column: _field_type(df[column]) for column in df.columns}
    layer.dataProvider().addAttributes([QgsField(str(column), field_type) for column, field_type in types.items()])
    layer.updateFields()
    return layer, types


def _attributes(row, types):
    return [_python_value(row[column], field_type) for column, field_type in types.items()]


def _categorized(layer, field, colors, symbol_factory):
    categories = []
    present = set(str(v) for v in layer.uniqueValues(layer.fields().indexOf(field)))
    for value in sorted(present):
        symbol = symbol_factory(colors.get(value, "#64748b"))
        categories.append(QgsRendererCategory(value, symbol, value))
    layer.setRenderer(QgsCategorizedSymbolRenderer(field, categories))


def _fill(color):
    return QgsFillSymbol.createSimple(
        {"color": color + "26", "outline_color": color, "outline_width": "0.5"}  # ~15% fill opacity
    )


def _line(color):
    return QgsLineSymbol.createSimple({"color": color, "width": "0.6"})


def _marker(color):
    return QgsMarkerSymbol.createSimple({"name": "circle", "color": color, "size": "3", "outline_color": "#ffffff"})


# --------------------------------------------------------------- layers --


def results_layer(results_df, footprints, name, sensor_colors):
    """Scene footprints from sat_search, one feature per DataFrame row, styled by sensor."""
    layer, types = _memory_layer("MultiPolygon", name, results_df)
    features = []
    for _, row in results_df.iterrows():
        feature = QgsFeature(layer.fields())
        feature.setAttributes(_attributes(row, types))
        footprint = footprints.get((row.get("product"), row.get("id")))
        if footprint:
            geometry = geometry_from_geojson(footprint)
            if not geometry.isEmpty():
                geometry.convertToMultiType()
                feature.setGeometry(geometry)
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    if "sensor" in types:
        _categorized(layer, "sensor", sensor_colors, _fill)
    return layer


def selected_rows(layer, results_df):
    """Rows of `results_df` whose (product, id) match the layer's selected features."""
    keys = {(f["product"], f["id"]) for f in layer.selectedFeatures()}
    if not keys:
        return results_df.iloc[0:0]
    mask = [(p, i) in keys for p, i in zip(results_df["product"], results_df["id"])]
    return results_df[mask]


def positions_layer(snapshot_df, name, platform_colors):
    """Current sub-satellite points from sat_orbit.snapshot()."""
    layer, types = _memory_layer("Point", name, snapshot_df)
    features = []
    for _, row in snapshot_df.iterrows():
        feature = QgsFeature(layer.fields())
        feature.setAttributes(_attributes(row, types))
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(float(row["lon"]), float(row["lat"]))))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    _categorized(layer, "satellite", platform_colors, _marker)
    return layer


def tracks_layer(tracks, name, platform_colors):
    """Ground tracks from sat_orbit.ground_track(): {satellite: [[(lat, lon), ...], ...]}."""
    layer = QgsVectorLayer("MultiLineString?crs=EPSG:4326", name, "memory")
    layer.dataProvider().addAttributes([QgsField("satellite", _STRING)])
    layer.updateFields()
    features = []
    for satellite, segments in tracks.items():
        lines = [[QgsPointXY(float(lon), float(lat)) for lat, lon in segment] for segment in segments if len(segment) > 1]
        if not lines:
            continue
        feature = QgsFeature(layer.fields())
        feature.setAttributes([satellite])
        feature.setGeometry(QgsGeometry.fromMultiPolylineXY(lines))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    _categorized(layer, "satellite", platform_colors, _line)
    return layer
