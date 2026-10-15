"""Independent cancellable history presentation lane; no assistant state access."""
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot
from services.infra.details import load_asset_details
from ui_qt.workers import TaskRunner


def _read(payload, cancel, progress):
    if cancel.is_set(): return {}
    details = load_asset_details(payload['db_path'], payload['asset_id'], payload['component_id'] or None,
                                 limit=payload['limit'])
    return {} if cancel.is_set() else {'binding': payload, 'details': details}


class AssetDetailsController(QObject):
    changed = Signal()
    assetSelected = Signal(str)

    def __init__(self, db_path, *, preview_limit=100, parent=None):
        super().__init__(parent)
        if type(preview_limit) is not int or not 1 <= preview_limit <= 10000:
            raise ValueError('preview_limit must be between 1 and 10000')
        self._db_path = str(Path(db_path).resolve())
        self._limit = preview_limit
        self._scope_ids = set()
        self._scope_hash = ''
        self._asset_id = self._component_id = self._error = ''
        self._details = {}; self._components = []
        self._busy = self._closed = False
        self._runner = TaskRunner(parent=self)
        self._runner.succeeded.connect(self._succeeded)
        self._runner.failed.connect(self._failed)

    @Property(str, notify=changed)
    def scopeHash(self): return self._scope_hash

    @Property(str, notify=changed)
    def assetId(self): return self._asset_id

    @Property(str, notify=changed)
    def componentId(self): return self._component_id

    @Property(bool, notify=changed)
    def busy(self): return self._busy

    @Property(str, notify=changed)
    def errorText(self): return self._error

    @Property('QVariantMap', notify=changed)
    def details(self): return deepcopy(self._details)

    @Property('QVariantList', notify=changed)
    def components(self): return deepcopy(self._components)

    @Property(str, notify=changed)
    def historyHash(self): return self._details.get('content_hash', '')

    @Property(str, notify=changed)
    def historyAsOf(self): return self._details.get('as_of', '')

    def _clear(self):
        self._runner.cancel('asset-details')
        self._asset_id = self._component_id = ''
        self._details = {}; self._components = []
        self._busy = False

    def setScope(self, asset_ids, snapshot_hash):
        """Trusted parent supplies IDs from the complete current asset snapshot."""
        if self._closed: return
        self._clear(); self._error = ''
        if (not isinstance(asset_ids, (list, tuple)) or any(not isinstance(i, str) or not i for i in asset_ids)
                or not isinstance(snapshot_hash, str) or (asset_ids and not snapshot_hash)):
            self._scope_ids = set(); self._scope_hash = ''
            self._error = '资产筛选范围无效，请重新查询。'
        else:
            self._scope_ids = set(asset_ids); self._scope_hash = snapshot_hash
        self.changed.emit()

    def _start(self):
        self._details = {}; self._error = ''; self._busy = True
        self._runner.start('asset-details', _read, {'db_path':self._db_path, 'asset_id':self._asset_id,
            'component_id':self._component_id, 'scope_hash':self._scope_hash, 'limit':self._limit})
        self.changed.emit()

    @Slot(str)
    def selectAsset(self, asset_id):
        if self._closed: return
        self._clear()
        if asset_id not in self._scope_ids:
            self._error = '该资产不在当前完整筛选范围内，请重新查询或选择。'
            self.changed.emit(); return
        self._asset_id = asset_id
        self._start(); self.assetSelected.emit(asset_id)

    @Slot(str)
    def selectComponent(self, component_id):
        if self._closed: return
        if not self._asset_id or (component_id and component_id not in {c['id'] for c in self._components}):
            self._error = '请选择当前资产所属的构件。'
            self.changed.emit(); return
        self._component_id = component_id
        self._start()

    @Slot()
    def cancel(self):
        if self._closed: return
        self._runner.cancel('asset-details'); self._busy = False
        self._error = '已取消历史查询。'; self.changed.emit()

    @Slot(str, object)
    def _succeeded(self, task_id, result):
        if self._closed or not result: return
        bound = result['binding']
        if (bound['asset_id'],bound['component_id'],bound['scope_hash']) != (self._asset_id,self._component_id,self._scope_hash): return
        self._details = deepcopy(result['details']); self._components = deepcopy(self._details['components'])
        self._busy = False; self._error = ''; self.changed.emit()

    @Slot(str, str)
    def _failed(self, task_id, message):
        if self._closed: return
        self._busy = False; self._details = {}
        self._error = '历史查询失败：资产/构件可能已改变，或数据结构未准备；不会自动迁移或写入。'
        self.changed.emit()

    @Slot()
    def close(self, *, wait=False):
        self._closed = True; self._busy = False
        self._runner.close(wait=wait)
