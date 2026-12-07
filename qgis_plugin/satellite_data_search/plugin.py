"""QGIS plugin entry point: a toolbar button and Web menu item that show the dock."""
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
MENU = "&Satellite Data Search"


class SatelliteDataSearchPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock = None

    def initGui(self):
        self.action = QAction(
            QIcon(os.path.join(PLUGIN_DIR, "icon.svg")), "Satellite Data Search", self.iface.mainWindow()
        )
        self.action.setCheckable(True)
        self.action.setToolTip("Search, download and forecast satellite acquisitions over an AOI")
        self.action.triggered.connect(self.toggle_dock)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToWebMenu(MENU, self.action)

    def toggle_dock(self, checked):
        if self.dock is None:
            from .dock import SatelliteSearchDock  # imported late so a broken core can't stop QGIS loading

            self.dock = SatelliteSearchDock(self.iface, self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            self.dock.visibilityChanged.connect(self.action.setChecked)
        self.dock.setVisible(checked)

    def unload(self):
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.action is not None:
            self.iface.removePluginWebMenu(MENU, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
