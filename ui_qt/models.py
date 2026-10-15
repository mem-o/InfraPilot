"""Detached asset rows for the QML read-only workspace."""
from copy import deepcopy
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt


class AssetListModel(QAbstractListModel):
    FIELDS = ('id', 'name', 'asset_type', 'source_id', 'external_id', 'crs')
    NAMES = ('assetId', 'assetName', 'assetType', 'sourceId', 'externalId', 'crs')

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def roleNames(self):
        return {int(Qt.ItemDataRole.UserRole) + n: name.encode()
                for n, name in enumerate(self.NAMES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        offset = int(role) - int(Qt.ItemDataRole.UserRole)
        if 0 <= offset < len(self.FIELDS):
            value = self._rows[index.row()].get(self.FIELDS[offset])
            return '' if value is None else value
        return None

    def replace(self, rows):
        detached = deepcopy(rows)
        self.beginResetModel()
        self._rows = detached
        self.endResetModel()
