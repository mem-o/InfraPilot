"""Role navigation is owned by the Qt runtime; all pages share AppContext."""
from PySide6.QtCore import Signal, Slot
from ui_qt.controllers.common import ViewController


class MainController(ViewController):
    navigate=Signal(str)
    @Slot(str)
    def openRole(self,role):
        if not self._closed and role in ('admin','inspector','decision','engineer','workspace'):self.navigate.emit(role)
