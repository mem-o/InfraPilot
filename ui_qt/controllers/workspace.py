"""Qt-only presentation of trusted, background-owned workspace services."""
from copy import deepcopy
from functools import partial
import json
from PySide6.QtCore import QObject, Property, Signal, Slot

from services.mas.model_client import DeepSeekAgentModel
from ui_qt.workspace_services import WorkspaceServices
from ui_qt.models import AssetListModel
from ui_qt.workers import TaskRunner

FILTER_LABELS = {'all': '全部资产', 'road': '道路', 'bridge': '桥梁', 'tunnel': '隧道'}
SOURCE_LABELS = {'simulated': '模拟', 'ltpp': 'LTPP', 'vehicle': '检测车',
                 'legacy': '历史系统', 'manual': '人工', 'unattributed': '未归属'}


class WorkspaceController(QObject):
    changed = Signal()
    settingsRequested = Signal()
    assetSelected = Signal(str)

    def __init__(self, context, *, preview_limit=100, data_mode='外部传入上下文',
                 state_dir=None, model=None, model_provider=None, model_root=None, model_mode=None, parent=None):
        super().__init__(parent)
        if type(preview_limit) is not int or not 1 <= preview_limit <= 10000:
            raise ValueError('preview_limit must be between 1 and 10000')
        self.context = context
        self._services = WorkspaceServices(context.storage.db_path, state_dir=state_dir, model_root=model_root)
        self._model = model
        self._model_provider = model_provider
        self._operation_busy = False
        self._operation_error = ''
        self._operation = ''
        self._view = {}
        self._full_snapshot = {}
        self._query_ref = {}
        self._artifacts = []
        self._report_text = ''
        self._knowledge_results = []
        self._knowledge_status = '本地模型尚未检查；未配置时将明确使用 BM25 降级检索'
        self._knowledge_diagnostics = {}
        self._local_model_status = {}
        self._progress = []
        self._limit = preview_limit
        self._data_mode = data_mode
        self._assets = AssetListModel(self)
        self._snapshot = {}
        self._busy = False
        self._closed = False
        self._error = ''
        self._filter_label = '尚未查询'
        self._asset_type_filter = 'all'
        from ui_qt.controllers.asset_details import AssetDetailsController
        from ui_qt.controllers.map import WorkspaceMapController
        self._details = AssetDetailsController(context.storage.db_path, parent=self)
        self._map = WorkspaceMapController(parent=self)
        self._map.assetSelected.connect(self.selectAsset)
        self._details.assetSelected.connect(self.assetSelected.emit)
        self._runner = TaskRunner(parent=self)
        self._runner.succeeded.connect(self._succeeded)
        self._runner.failed.connect(self._failed)
        self._runner.progress.connect(self._progressed)

    @Property(QObject, constant=True)
    def assets(self):
        return self._assets

    @Property(QObject, constant=True)
    def mapController(self):
        return self._map

    @Property(QObject, constant=True)
    def detailsController(self):
        return self._details

    @Property(str, notify=changed)
    def assetTypeFilter(self):
        return self._asset_type_filter

    @Slot(str)
    def selectAsset(self, asset_id):
        if not self._closed:
            self._details.selectAsset(asset_id)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(int, notify=changed)
    def totalCount(self):
        return self._snapshot.get('total_count', 0)

    @Property(int, notify=changed)
    def returnedCount(self):
        return self._snapshot.get('returned_count', 0)

    @Property('QVariantMap', notify=changed)
    def sourceCounts(self):
        return deepcopy(self._snapshot.get('source_counts', {}))

    @Property(str, notify=changed)
    def sourceSummary(self):
        return ' · '.join(f'{SOURCE_LABELS.get(k, k)} {v}' for k, v in sorted(self.sourceCounts.items())) or '暂无来源记录'

    @Property(str, notify=changed)
    def snapshotId(self):
        return self._snapshot.get('id', '')

    @Property(str, notify=changed)
    def snapshotHash(self):
        return self._snapshot.get('content_hash', '')

    @Property(str, notify=changed)
    def asOf(self):
        return self._snapshot.get('as_of', '')

    @Property(str, notify=changed)
    def errorText(self):
        return self._error

    @Property(str, notify=changed)
    def filterLabel(self):
        return self._filter_label

    @Property(str, constant=True)
    def dataMode(self):
        return self._data_mode

    @property
    def snapshot(self):
        return deepcopy(self._snapshot)

    def _clear(self):
        self._snapshot = {}
        self._full_snapshot = {}
        self._query_ref = {}
        self._artifacts = []
        self._report_text = ''
        self._assets.replace([])
        self._map.clear()
        self._details.setScope([], '')

    @Slot(str)
    def refresh(self, asset_type='all'):
        if self._closed:
            return
        self._runner.cancel('asset-query')
        self._clear()
        self._error = ''
        if asset_type not in FILTER_LABELS:
            self._busy = False
            self._filter_label = '筛选无效'
            self._error = '请选择列表中的资产类型。'
            self.changed.emit()
            return
        self._busy = True
        self._asset_type_filter = asset_type
        self._filter_label = FILTER_LABELS[asset_type]
        self.changed.emit()
        filters = {} if asset_type == 'all' else {'asset_type': asset_type}
        self._runner.start('asset-query', self._services.perform,
                           {'operation':'query', 'filters':filters, 'limit':self._limit})

    @Slot()
    def cancelQuery(self):
        if self._closed:
            return
        self._runner.cancel('asset-query')
        self._busy = False
        self._error = '已取消查询。'
        self.changed.emit()

    @Property(bool, notify=changed)
    def operationBusy(self): return self._operation_busy

    @Property(str, notify=changed)
    def operationError(self): return self._operation_error

    @Property(str, notify=changed)
    def sessionId(self): return self._view.get('session_id', '')

    @Property('QVariantList', notify=changed)
    def sessions(self): return deepcopy(self._view.get('sessions', []))

    @Property('QVariantList', notify=changed)
    def messages(self): return deepcopy(self._view.get('messages', []))

    @Property('QVariantList', notify=changed)
    def events(self): return deepcopy(self._view.get('events', []) + self._progress)

    @Property('QVariantList', notify=changed)
    def evidence(self): return deepcopy(self._view.get('evidence', []))

    @Property('QVariantMap', notify=changed)
    def pendingAction(self): return deepcopy(self._view.get('pending_action', {}))

    @Property('QVariantMap', notify=changed)
    def importPreview(self): return deepcopy(self._view.get('import_preview', {}))

    @Property('QVariantMap', notify=changed)
    def lastReceipt(self): return deepcopy(self._view.get('last_receipt', {}))

    @Property(str, notify=changed)
    def runStatus(self): return self._view.get('run_status', 'ready')

    @Property(str, notify=changed)
    def modelStatus(self):
        if self._model is None: return 'DeepSeek 未配置，助手不可用；可继续本地查询、导入和报告'
        if isinstance(self._model, DeepSeekAgentModel): return 'DeepSeek 原生工具模型 · 六角色 · 请求将使用已配置 API'
        return 'mock / 注入脚本模型 · 非真实 API 验证'

    @Property(str, notify=changed)
    def datasetId(self): return self._query_ref.get('dataset_id', '')

    @property
    def fullSnapshot(self): return deepcopy(self._full_snapshot)

    @Property('QVariantList', notify=changed)
    def artifacts(self): return deepcopy(self._artifacts)

    @Property('QVariantList', notify=changed)
    def assistantArtifacts(self): return deepcopy(self._view.get('assistant_artifacts', []))

    @Property(str, notify=changed)
    def reportText(self): return self._report_text

    @Property(str, notify=changed)
    def knowledgeStatus(self): return self._knowledge_status

    @Property('QVariantMap', notify=changed)
    def localModelStatus(self): return deepcopy(self._local_model_status)

    @Property(str, notify=changed)
    def localModelSummary(self):
        return self._local_model_status.get('summary', '本地模型文件尚未检查；实际检索能力以检索诊断为准。')

    @Property(str, notify=changed)
    def knowledgeSummary(self):
        diagnostics = self._knowledge_diagnostics
        mode = diagnostics.get('retrieval_mode', '未执行' if diagnostics else '尚未检索')
        degraded = bool(diagnostics.get('degradation') or diagnostics.get('backend_errors'))
        if degraded or mode in ('bm25_only', 'hybrid_no_reranker'):
            status = '是'
        elif mode == 'hybrid_reranked':
            status = '否'
        else:
            status = '未判定'
        return f'retrieval_mode：{mode} · 降级：{status} · 结果：{len(self._knowledge_results)}'

    @Property(str, notify=changed)
    def knowledgeDiagnosticsText(self):
        # Keep the complete latest search diagnostics, even after an import
        # updates the separate operation status. Never infer a retrieval mode.
        return (json.dumps(self._knowledge_diagnostics, ensure_ascii=False, indent=2)
                if self._knowledge_diagnostics else self._knowledge_status)

    @Property('QVariantList', notify=changed)
    def knowledgeResults(self): return deepcopy(self._knowledge_results)

    @Property(str, notify=changed)
    def transcriptText(self):
        rows = []
        for entry in self.messages:
            message = entry['message']
            if message.get('role') == 'system': continue
            content = message.get('content') or ''
            if message.get('tool_calls'):
                content += '\n工具请求：' + json.dumps(message['tool_calls'], ensure_ascii=False)
            rows.append(message.get('role', '') + ': ' + str(content))
        return '\n\n'.join(rows)

    @Property(str, notify=changed)
    def eventText(self):
        return '\n'.join(e.get('kind', '') + ': ' + json.dumps(e.get('data', {}), ensure_ascii=False)
                         for e in self.events)

    @Slot()
    def refreshModel(self):
        if not self._closed:
            self._current_model()
            self.changed.emit()

    def setModel(self, model, mode=None):
        """Trusted app update. An in-flight job retains its own captured model."""
        self._model = model
        self.changed.emit()

    def _current_model(self):
        if self._model_provider is not None:
            self._model = self._model_provider()
        return self._model

    def _start(self, operation, values=None, *, model=None):
        if self._closed or self._operation_busy: return False
        self._operation_busy = True
        self._operation_error = ''
        self._operation = operation
        self._progress = []
        self.changed.emit()
        # Capture only Python services/model; no worker holds a QObject/context.
        fn = partial(self._services.perform, model=model)
        self._runner.start('operation', fn,
            {'operation':operation, 'session_id':self.sessionId, **(values or {})})
        return True

    @Slot()
    def initialize(self):
        if not self._closed:
            self._current_model()
            self._start('initialize')

    @Slot()
    def openSettings(self):
        if not self._closed: self.settingsRequested.emit()

    @Slot(str)
    def newSession(self, title='新工作会话'):
        self._start('new_session', {'title':title})

    @Slot(str)
    def selectSession(self, sid):
        self._start('select_session', {'session_id':sid})

    @Slot(str)
    def sendMessage(self, text):
        if self._closed or self._operation_busy or not text.strip(): return
        model = self._current_model()
        if model is None:
            self._operation_error = 'DeepSeek 未配置，请在设置中配置后再发送。'
            self.changed.emit(); return
        self._start('message', {'text':text}, model=model)

    @Slot(str, str)
    def prepareImport(self, path, mapping=''):
        if not path.strip(): return
        self._start('prepare_import', {'path':path, 'mapping':mapping})

    @Slot(str, str, bool)
    def confirmAction(self, action_id, payload_hash, approved):
        if self._closed or self._operation_busy: return
        displayed = self.pendingAction
        if (type(approved) is not bool or not displayed or displayed.get('id') != action_id
                or displayed.get('payload_hash') != payload_hash or displayed.get('session_id') != self.sessionId):
            self._operation_error = '确认与当前显示的预览不匹配；请重新查看预览。'
            self.changed.emit(); return
        self._start('confirm', {'action_id':action_id, 'payload_hash':payload_hash,
                               'approved':approved}, model=self._current_model())

    @Slot()
    def generateReport(self):
        if not self.datasetId or self._busy: return
        self._start('report', self._query_ref)

    @Slot(str)
    def openArtifact(self, artifact_id):
        if self._closed or self._operation_busy: return
        item = next((a for a in self.artifacts + self.assistantArtifacts if a['id'] == artifact_id), None)
        if item is None:
            self._operation_error = '只能打开已登记且经过哈希校验的本地工件 ID。'
            self.changed.emit(); return
        self._start('open_artifact', {'artifact_id':item['id'],
                    'artifact_session_id':item['session_id'], 'artifact_run_id':item['run_id']})

    @Slot(str, str)
    def importKnowledge(self, path, metadata):
        if path.strip() and metadata.strip():
            self._start('knowledge_import', {'path':path, 'metadata':metadata})

    @Slot(str, str)
    def searchKnowledge(self, query, filters='{}'):
        if query.strip(): self._start('knowledge_search', {'query':query, 'filters':filters})

    @Slot()
    def checkLocalModels(self):
        self._start('model_status')

    @Slot()
    def cancelOperation(self):
        if self._closed: return
        self._runner.cancel('operation')
        self._operation_busy = False
        self._operation_error = '已请求取消；进行中的调用结束后停止。取消不会批准待确认动作。'
        self.changed.emit()

    @Slot(str, object)
    def _progressed(self, task_id, event):
        if not self._closed and task_id == 'operation':
            self._progress.append(deepcopy(event)); self.changed.emit()

    @Slot(str, object)
    def _succeeded(self, task_id, result):
        if self._closed or not result: return
        if 'snapshot' in result and (task_id == 'asset-query' or not self._busy):
            if result['dataset_id'] != self.datasetId:
                self._artifacts = []
                self._report_text = ''
            self._snapshot = deepcopy(result['snapshot'])
            self._full_snapshot = deepcopy(result['full_snapshot'])
            self._query_ref = {k:result[k] for k in ('dataset_id','query_session_id','query_run_id')}
            self._assets.replace(result['snapshot']['rows'])
            self._map.setSnapshot(self._full_snapshot, self.datasetId)
            self._details.setScope([row['id'] for row in self._full_snapshot['full_rows']], self.snapshotHash)
            self._asset_type_filter = result['snapshot']['filters'].get('asset_type', 'all')
            self._filter_label = FILTER_LABELS.get(result['snapshot']['filters'].get('asset_type', 'all'), '已恢复筛选')
            if task_id == 'asset-query': self._busy = False
        if task_id == 'operation':
            self._operation_busy = False
            self._progress = []
            if 'open_artifact_url' in result:
                from PySide6.QtGui import QDesktopServices
                from PySide6.QtCore import QUrl
                if not QDesktopServices.openUrl(QUrl(result['open_artifact_url'])):
                    self._operation_error = '系统未能打开已校验的本地文件。'
            if 'session_id' in result:
                self._view = deepcopy(result)
            if result.get('notice'):
                self._operation_error = result['notice']
            if 'run_result' in result:
                self._view['run_status'] = result['run_result']['status']
                if result['run_result']['status'] in ('failed', 'interrupted'):
                    self._operation_error = result['run_result']['message']
            if result.get('artifact_error'):
                self._operation_error = result['artifact_error']
            if 'artifacts' in result and result.get('reported_dataset_id') == self.datasetId:
                self._artifacts = deepcopy(result['artifacts'])
                self._report_text = result.get('report_text', '')
            if 'knowledge_results' in result:
                self._knowledge_results = deepcopy(result['knowledge_results'])
                self._knowledge_diagnostics = deepcopy(result['knowledge_diagnostics'])
            if 'knowledge_status' in result:
                self._knowledge_status = result['knowledge_status']
            if 'local_model_status' in result:
                self._local_model_status = deepcopy(result['local_model_status'])
            receipt = self.lastReceipt
            if receipt.get('error') == 'stale_preview':
                self._operation_error = '预览已过期：目标数据已改变。请重新预览并再次明确确认。'
            elif receipt.get('error') == 'approval_denied':
                self._operation_error = '已拒绝本次操作，未写入业务数据。'
        self.changed.emit()
        if task_id == 'operation' and self._operation == 'initialize' and not self.datasetId and not self._busy:
            self.refresh('all')

    @Slot(str, str)
    def _failed(self, task_id, message):
        if self._closed: return
        if task_id == 'asset-query':
            self._busy = False
            self._error = '数据未准备或查询失败。请检查已有数据库结构；此界面不会自动迁移。'
        elif task_id == 'operation':
            self._operation_busy = False
            self._operation_error = message + '。请检查本地文件/映射、会话状态和模型配置；不会自动批准或迁移。'
        self.changed.emit()

    @Slot()
    def close(self, *, wait=False):
        self._closed = True
        self._busy = False
        self._operation_busy = False
        self._map.close(wait=wait)
        self._details.close(wait=wait)
        self._runner.close(wait=wait)
