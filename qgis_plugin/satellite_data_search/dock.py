"""The plugin's dock panel: Setup, Search, Download, Forecast and Orbit tabs.

Everything that talks to Earth Engine, NASA CMR or CelesTrak runs in a
QgsTask so QGIS stays responsive; layers and tables are only touched back on
the main thread, in each task's on_finished callback.
"""
import importlib
import os
import site
import sys
from datetime import date, timedelta

from qgis.core import QgsApplication, QgsMapLayerProxyModel, QgsProject, QgsRasterLayer, QgsTask
from qgis.gui import QgsFileWidget, QgsMapLayerComboBox
from qgis.PyQt.QtCore import QDate, QObject, QSettings, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDateEdit,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import core_loader, deps, layers

# Same order and names as sat_search.SENSOR_PRODUCTS (checked by the tests).
SENSORS = ["Sentinel-2", "Sentinel-1", "Landsat", "NISAR", "MODIS", "Sentinel-6"]
DEFAULT_OFF = {"Sentinel-6"}  # ocean-only altimetry: rarely wanted over land
SETTINGS_PREFIX = "satellite_data_search/"


def _polygon_filter():
    try:  # QGIS >= 3.34
        from qgis.core import Qgis

        return Qgis.LayerFilter.PolygonLayer
    except AttributeError:
        return QgsMapLayerProxyModel.PolygonLayer


def _directory_mode():
    return getattr(QgsFileWidget, "GetDirectory", None) or QgsFileWidget.StorageMode.GetDirectory


class _Messenger(QObject):
    """Carries log lines from worker threads to the dock (queued across threads)."""

    message = pyqtSignal(str)


def fill_table(table, df, columns=None):
    """Show a DataFrame in a QTableWidget (read-only, floats to 2 decimals)."""
    columns = [c for c in (columns or list(df.columns)) if c in df.columns]
    table.clear()
    table.setColumnCount(len(columns))
    table.setRowCount(len(df))
    table.setHorizontalHeaderLabels(columns)
    for r, (_, row) in enumerate(df.iterrows()):
        for c, column in enumerate(columns):
            value = row[column]
            if layers._is_missing(value):
                text = ""
            elif isinstance(value, float):
                text = f"{value:.2f}"
            else:
                text = str(value)
            table.setItem(r, c, QTableWidgetItem(text))
    table.resizeColumnsToContents()


class SatelliteSearchDock(QDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("Satellite Data Search", parent)
        self.setObjectName("SatelliteDataSearchDock")
        self.iface = iface
        self._tasks = []
        self._ee_ready = False
        self._results_df = None
        self._shown_df = None
        self._footprints = {}
        self._search_aoi = None
        self._layer_ids = {}
        self._forecast_df = None
        self._passes_df = None
        self._messenger = _Messenger()
        self._messenger.message.connect(self.log)

        root = QWidget()
        outer = QVBoxLayout(root)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._setup_tab(), "Setup")
        self.tabs.addTab(self._search_tab(), "Search")
        self.tabs.addTab(self._download_tab(), "Download")
        self.tabs.addTab(self._forecast_tab(), "Forecast")
        self.tabs.addTab(self._orbit_tab(), "Orbit")
        outer.addWidget(self.tabs)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(500)
        self.log_box.setMaximumHeight(140)
        outer.addWidget(self.log_box)
        self.setWidget(root)
        self.refresh_dependencies()

    # ------------------------------------------------------------ UI --

    def _setup_tab(self):
        w = QWidget()
        form = QFormLayout(w)
        self.deps_label = QLabel()
        self.deps_label.setWordWrap(True)
        self.install_button = QPushButton("Install missing packages")
        self.install_button.clicked.connect(self.install_dependencies)
        form.addRow(self.deps_label)
        form.addRow(self.install_button)

        self.project_edit = QLineEdit(QSettings().value(SETTINGS_PREFIX + "ee_project", "", type=str))
        self.project_edit.setPlaceholderText("your-cloud-project-id")
        form.addRow("Earth Engine project", self.project_edit)
        self.connect_button = QPushButton("Connect to Earth Engine")
        self.connect_button.clicked.connect(self.connect_earth_engine)
        form.addRow(self.connect_button)
        self.ee_label = QLabel("Not connected. A browser window opens the first time to sign in.")
        self.ee_label.setWordWrap(True)
        form.addRow(self.ee_label)
        return w

    def _search_tab(self):
        w = QWidget()
        box = QVBoxLayout(w)

        aoi = QGroupBox("Area of interest")
        aoi_form = QFormLayout(aoi)
        self.layer_radio = QRadioButton("Polygon layer")
        self.layer_radio.setChecked(True)
        self.aoi_combo = QgsMapLayerComboBox()
        self.aoi_combo.setFilters(_polygon_filter())
        aoi_form.addRow(self.layer_radio, self.aoi_combo)
        self.selected_only = QCheckBox("Selected features only")
        aoi_form.addRow("", self.selected_only)
        self.extent_radio = QRadioButton("Current map extent")
        aoi_form.addRow(self.extent_radio)
        box.addWidget(aoi)

        when = QGroupBox("Dates and sensors")
        when_form = QFormLayout(when)
        today = QDate.currentDate()
        self.start_edit = QDateEdit(today.addDays(-30))
        self.end_edit = QDateEdit(today)
        for edit in (self.start_edit, self.end_edit):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
        when_form.addRow("Start", self.start_edit)
        when_form.addRow("End", self.end_edit)
        self.sensor_boxes = {}
        sensor_row = QWidget()
        sensor_grid = QVBoxLayout(sensor_row)
        sensor_grid.setContentsMargins(0, 0, 0, 0)
        for name in SENSORS:
            check = QCheckBox(name)
            check.setChecked(name not in DEFAULT_OFF)
            self.sensor_boxes[name] = check
            sensor_grid.addWidget(check)
        when_form.addRow("Sensors", sensor_row)
        box.addWidget(when)

        filters = QGroupBox("Filter")
        filters_form = QFormLayout(filters)
        self.min_cov = QDoubleSpinBox()
        self.min_cov.setRange(0, 100)
        self.min_cov.setValue(50)
        self.min_cov.setSuffix(" %")
        self.max_cloud = QDoubleSpinBox()
        self.max_cloud.setRange(0, 100)
        self.max_cloud.setValue(30)
        self.max_cloud.setSuffix(" %")
        filters_form.addRow("Min. AOI coverage", self.min_cov)
        filters_form.addRow("Max. cloud cover", self.max_cloud)
        box.addWidget(filters)

        buttons = QHBoxLayout()
        self.search_button = QPushButton("Search")
        self.search_button.clicked.connect(self.run_search)
        self.filter_button = QPushButton("Apply filter")
        self.filter_button.clicked.connect(self.show_results)
        buttons.addWidget(self.search_button)
        buttons.addWidget(self.filter_button)
        box.addLayout(buttons)
        box.addStretch()
        return w

    def _download_tab(self):
        w = QWidget()
        form = QFormLayout(w)
        hint = QLabel(
            "Select footprints on the map or in the results layer's attribute table, then download. "
            "Earth Engine products are clipped to the AOI; Sentinel-1, NISAR, HLS and Sentinel-6 "
            "come as full files from their archive and need a free NASA Earthdata login."
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        self.out_dir = QgsFileWidget()
        self.out_dir.setStorageMode(_directory_mode())
        self.out_dir.setFilePath(
            QSettings().value(
                SETTINGS_PREFIX + "download_dir",
                os.path.join(os.path.expanduser("~"), "satellite-data-search", "downloads"),
                type=str,
            )
        )
        form.addRow("Download folder", self.out_dir)
        self.ed_user = QLineEdit()
        self.ed_password = QLineEdit()
        self.ed_password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Earthdata username", self.ed_user)
        form.addRow("Earthdata password", self.ed_password)
        note = QLabel("The login is only kept in memory for this session.")
        note.setWordWrap(True)
        form.addRow(note)
        self.add_rasters = QCheckBox("Add downloaded GeoTIFFs to the map")
        self.add_rasters.setChecked(True)
        form.addRow(self.add_rasters)
        self.download_button = QPushButton("Download selected scenes")
        self.download_button.clicked.connect(self.run_download)
        form.addRow(self.download_button)
        return w

    def _forecast_tab(self):
        w = QWidget()
        box = QVBoxLayout(w)
        hint = QLabel(
            "Predicts future acquisitions over the AOI from the gap pattern of recent ones, "
            "instead of each mission's nominal repeat cycle."
        )
        hint.setWordWrap(True)
        box.addWidget(hint)
        form = QFormLayout()
        self.history_days = QSpinBox()
        self.history_days.setRange(20, 365)
        self.history_days.setValue(60)
        self.history_days.setSuffix(" days")
        self.horizon_days = QSpinBox()
        self.horizon_days.setRange(1, 365)
        self.horizon_days.setValue(90)
        self.horizon_days.setSuffix(" days")
        form.addRow("History used", self.history_days)
        form.addRow("Forecast horizon", self.horizon_days)
        box.addLayout(form)
        buttons = QHBoxLayout()
        self.forecast_button = QPushButton("Build forecast")
        self.forecast_button.clicked.connect(self.run_forecast)
        self.forecast_csv = QPushButton("Save CSV...")
        self.forecast_csv.clicked.connect(lambda: self._save_csv(self._forecast_df, "overpass_forecast.csv"))
        buttons.addWidget(self.forecast_button)
        buttons.addWidget(self.forecast_csv)
        box.addLayout(buttons)
        self.forecast_table = self._table()
        box.addWidget(self.forecast_table)
        return w

    def _orbit_tab(self):
        w = QWidget()
        box = QVBoxLayout(w)
        hint = QLabel(
            "Live positions and ground tracks from current CelesTrak TLEs, and the passes within "
            "swath range of the AOI centre. No Earth Engine or login needed."
        )
        hint.setWordWrap(True)
        box.addWidget(hint)
        form = QFormLayout()
        self.orbit_days = QSpinBox()
        self.orbit_days.setRange(1, 30)
        self.orbit_days.setValue(7)
        self.orbit_days.setSuffix(" days")
        form.addRow("Predict passes for", self.orbit_days)
        box.addLayout(form)
        buttons = QHBoxLayout()
        self.orbit_button = QPushButton("Track satellites")
        self.orbit_button.clicked.connect(self.run_orbit)
        self.orbit_csv = QPushButton("Save CSV...")
        self.orbit_csv.clicked.connect(lambda: self._save_csv(self._passes_df, "orbital_passes.csv"))
        buttons.addWidget(self.orbit_button)
        buttons.addWidget(self.orbit_csv)
        box.addLayout(buttons)
        self.orbit_table = self._table()
        box.addWidget(self.orbit_table)
        return w

    @staticmethod
    def _table():
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        return table

    # ------------------------------------------------------- helpers --

    def log(self, text):
        self.log_box.appendPlainText(text)

    def _emit(self, text):
        self._messenger.message.emit(text)

    def _run(self, description, function, on_done):
        """Run `function(task)` in the background, then `on_done(result)` on the main thread."""

        def wrapped(task):
            # QgsTask.fromFunction drops falsy return values (and can't test a DataFrame's
            # truth value), so always hand it a non-empty dict.
            return {"value": function(task)}

        def finished(exception, result=None):
            self._tasks = [t for t in self._tasks if t is not task]
            if exception is not None:
                self.log(f"{description} failed: {exception}")
                return
            on_done(result["value"])

        task = QgsTask.fromFunction(description, wrapped, on_finished=finished)
        self._tasks.append(task)
        QgsApplication.taskManager().addTask(task)
        self.log(f"{description}...")
        return task

    def _ready(self, need_earth_engine=True):
        missing = deps.missing_requirements()
        if missing:
            self.log("Missing Python packages: " + ", ".join(missing) + ". Install them on the Setup tab.")
            self.tabs.setCurrentIndex(0)
            return False
        if need_earth_engine and not self._ee_ready:
            self.log("Connect to Earth Engine on the Setup tab first.")
            self.tabs.setCurrentIndex(0)
            return False
        return True

    def current_aoi(self):
        """The AOI as EPSG:4326 GeoJSON, from the chosen layer or the map extent."""
        if self.extent_radio.isChecked():
            canvas = self.iface.mapCanvas()
            return layers.aoi_from_extent(canvas.extent(), canvas.mapSettings().destinationCrs())
        return layers.aoi_from_layer(self.aoi_combo.currentLayer(), self.selected_only.isChecked())

    def _replace_layer(self, key, layer):
        project = QgsProject.instance()
        old_id = self._layer_ids.get(key)
        if old_id and project.mapLayer(old_id) is not None:
            project.removeMapLayer(old_id)
        project.addMapLayer(layer)
        self._layer_ids[key] = layer.id()

    def _save_csv(self, df, default_name):
        if df is None or df.empty:
            self.log("Nothing to save yet.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save CSV", default_name, "CSV (*.csv)")
        if path:
            df.to_csv(path, index=False)
            self.log(f"Saved {path}")

    # ------------------------------------------------- dependencies --

    def refresh_dependencies(self):
        missing = deps.missing_requirements()
        if missing:
            self.deps_label.setText("Missing Python packages: " + ", ".join(missing))
        else:
            self.deps_label.setText("All required Python packages are installed.")
        self.install_button.setEnabled(bool(missing))
        return missing

    def install_dependencies(self):
        missing = self.refresh_dependencies()
        if not missing:
            return
        python = deps.python_executable()
        self.log("Installing with " + python + ": " + " ".join(missing))

        def work(task):
            return deps.install(missing, python)

        def done(result):
            code, output = result
            tail = "\n".join(output.strip().splitlines()[-5:])
            if code != 0:
                self.log("pip failed:\n" + tail)
                return
            # pip --user may have created the user site folder just now; make it importable
            # without restarting QGIS.
            user_site = site.getusersitepackages()
            if os.path.isdir(user_site) and user_site not in sys.path:
                site.addsitedir(user_site)
            importlib.invalidate_caches()
            if self.refresh_dependencies():
                self.log("Installed, but QGIS can't import them yet. Please restart QGIS.")
            else:
                self.log("Packages installed.")

        self._run("Installing Python packages", work, done)

    # -------------------------------------------------- Earth Engine --

    def connect_earth_engine(self):
        if not self._ready(need_earth_engine=False):
            return
        project = self.project_edit.text().strip()
        if not project:
            self.log("Enter your Earth Engine (Google Cloud) project ID.")
            return
        QSettings().setValue(SETTINGS_PREFIX + "ee_project", project)

        def work(task):
            import ee

            try:
                ee.Initialize(project=project)
            except Exception:
                self._emit("Opening the browser to sign in to Earth Engine...")
                ee.Authenticate(auth_mode="localhost")
                ee.Initialize(project=project)
            return project

        def done(result):
            self._ee_ready = True
            self.ee_label.setText(f"Connected to Earth Engine (project {result}).")
            self.log("Earth Engine ready.")

        self._run("Connecting to Earth Engine", work, done)

    # -------------------------------------------------------- search --

    def selected_sensors(self):
        return [name for name, box in self.sensor_boxes.items() if box.isChecked()]

    def run_search(self):
        if not self._ready():
            return
        try:
            aoi = self.current_aoi()
        except ValueError as exc:
            self.log(str(exc))
            return
        sensors = self.selected_sensors()
        if not sensors:
            self.log("Tick at least one sensor.")
            return
        start = self.start_edit.date().toString("yyyy-MM-dd")
        end = self.end_edit.date().toString("yyyy-MM-dd")
        if start > end:
            self.log("The start date is after the end date.")
            return

        def work(task):
            import ee

            sat_search = core_loader.load("sat_search")

            def progress(label, count):
                self._emit(f"  {label}: {count} scene(s)")

            return sat_search.search_all(ee.Geometry(aoi), start, end, sensors=sensors, progress_cb=progress)

        def done(result):
            self._results_df, self._footprints = result
            self._search_aoi = aoi
            self._search_dates = (start, end)
            self.show_results()

        self._run(f"Searching {', '.join(sensors)} from {start} to {end}", work, done)

    def show_results(self):
        if self._results_df is None:
            self.log("Run a search first.")
            return
        sat_search = core_loader.load("sat_search")
        shown = sat_search.filter_scenes(
            self._results_df, min_aoi_cov_pct=self.min_cov.value(), max_cloud_pct=self.max_cloud.value()
        )
        self._shown_df = shown
        start, end = self._search_dates
        name = f"Scenes {start} to {end} ({len(shown)} of {len(self._results_df)})"
        layer = layers.results_layer(shown, self._footprints, name, sat_search.SENSOR_COLORS)
        self._replace_layer("results", layer)
        self.log(f"{len(self._results_df)} scene(s) found, {len(shown)} kept after filtering.")

    # ------------------------------------------------------ download --

    def run_download(self):
        if not self._ready():
            return
        layer = QgsProject.instance().mapLayer(self._layer_ids.get("results", ""))
        if layer is None or self._shown_df is None:
            self.log("Run a search first.")
            return
        rows = layers.selected_rows(layer, self._shown_df)
        if rows.empty:
            self.log("Select one or more footprints in the results layer first.")
            return
        sat_download = core_loader.load("sat_download")
        is_ee = rows["product"].isin(list(sat_download.EE_COLLECTION_BY_PRODUCT))
        ee_rows = rows[is_ee]
        cmr_rows = rows[~is_ee]
        if "link" in cmr_rows.columns:
            cmr_rows = cmr_rows[cmr_rows["link"].notna()]
        else:
            cmr_rows = cmr_rows.iloc[0:0]
        user, password = self.ed_user.text().strip(), self.ed_password.text()
        if not cmr_rows.empty and not (user and password):
            self.log("Enter your NASA Earthdata login to download archive products.")
            return
        out_dir = self.out_dir.filePath().strip()
        if not out_dir:
            self.log("Choose a download folder.")
            return
        QSettings().setValue(SETTINGS_PREFIX + "download_dir", out_dir)
        aoi = self._search_aoi

        def work(task):
            import ee

            def progress(i, total, message):
                self._emit("  " + message)
                task.setProgress(100.0 * i / max(total, 1))

            if not ee_rows.empty:
                sat_download.download_ee_rows(ee_rows, out_dir, ee.Geometry(aoi), progress)
            if not cmr_rows.empty:
                earthdata, asf_session = sat_download.build_earthdata_sessions(user, password)
                sat_download.download_cmr_rows(cmr_rows, out_dir, earthdata, asf_session, progress)
            paths = []
            for _, row in ee_rows.iterrows():
                paths.append(os.path.join(out_dir, sat_download.safe_name(row["product"]), f"{row['id']}.tif"))
            for _, row in cmr_rows.iterrows():
                ext = os.path.splitext(str(row["link"]))[1] or ".bin"
                paths.append(os.path.join(out_dir, sat_download.safe_name(row["product"]), f"{row['id']}{ext}"))
            return [p for p in paths if os.path.exists(p)]

        def done(paths):
            self.log(f"Downloaded {len(paths)} file(s) to {out_dir}")
            if self.add_rasters.isChecked():
                for path in paths:
                    if path.lower().endswith((".tif", ".tiff")):
                        raster = QgsRasterLayer(path, os.path.splitext(os.path.basename(path))[0])
                        if raster.isValid():
                            QgsProject.instance().addMapLayer(raster)

        self._run(f"Downloading {len(ee_rows) + len(cmr_rows)} scene(s)", work, done)

    # ------------------------------------------------------ forecast --

    def run_forecast(self):
        if not self._ready():
            return
        try:
            aoi = self.current_aoi()
        except ValueError as exc:
            self.log(str(exc))
            return
        history_days, horizon = self.history_days.value(), self.horizon_days.value()

        def work(task):
            import ee

            sat_forecast = core_loader.load("sat_forecast")
            today = date.today()
            start = (today - timedelta(days=history_days)).isoformat()
            history, _ = sat_forecast.gather_history(
                ee.Geometry(aoi), start, today.isoformat(), progress_cb=lambda label, n: self._emit(f"  {label}: {n}")
            )
            return sat_forecast.build_forecast(history, today, horizon)

        def done(forecast_df):
            self._forecast_df = forecast_df
            fill_table(self.forecast_table, forecast_df)
            self.log(f"{len(forecast_df)} predicted overpass(es) in the next {horizon} days.")

        self._run("Building the overpass forecast", work, done)

    # --------------------------------------------------------- orbit --

    def run_orbit(self):
        if not self._ready(need_earth_engine=False):
            return
        try:
            lat, lon = layers.aoi_centroid(self.current_aoi())
        except ValueError as exc:
            self.log(str(exc))
            return
        days = self.orbit_days.value()

        def work(task):
            sat_orbit = core_loader.load("sat_orbit")
            ts, satellites = sat_orbit.load_tles()
            if not satellites:
                raise RuntimeError("could not fetch any TLEs from CelesTrak")
            t_now, snapshot = sat_orbit.snapshot(satellites, ts, lat, lon)
            tracks = {name: sat_orbit.ground_track(sat, ts, t_now) for name, sat in satellites.items()}
            passes = sat_orbit.orbital_forecast(satellites, ts, t_now, lat, lon, forecast_days=days)
            return snapshot, tracks, passes, sat_orbit.PLATFORM_COLORS

        def done(result):
            snapshot, tracks, passes, colors = result
            self._replace_layer("tracks", layers.tracks_layer(tracks, "Ground tracks", colors))
            self._replace_layer("positions", layers.positions_layer(snapshot, "Satellite positions", colors))
            self._passes_df = passes
            fill_table(self.orbit_table, passes)
            self.log(f"{len(snapshot)} satellite(s) tracked, {len(passes)} pass(es) over the AOI in {days} days.")

        self._run("Tracking satellites", work, done)
