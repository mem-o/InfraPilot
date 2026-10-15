"""Python-only workspace adapters. Each job owns its SQLite lifetime.

No credential discovery, business migration or model-authored file paths. The
application supplies a model and state root; only an exact displayed approval
can reach the established ApprovalService. All artifact files are re-resolved.
"""
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, replace
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from uuid import uuid4

from services.storage import LocalStorage
from services.infra.contracts import ImportBatch, QuerySpec
from services.infra.imports import prepare_ltpp
from services.infra.repository import InfraRepository
from services.mas.approval import ApprovalService
from services.mas.artifacts import ArtifactService
from services.mas.business_tools import register_business_tools
from services.mas.contracts import ToolCall
from services.mas.knowledge import KnowledgeService
from services.mas.orchestrator import MASService
from services.mas.session_store import SessionStore
from services.mas.tool_registry import ToolContext, ToolRegistry

QUERY_TITLE = '__workspace_assets__'


class _ReportCancelled(Exception):
    """Internal cooperative stop between complete artifact service calls."""


class _DecisionCancellation:
    """Combine real UI cancellation with a model-less stop-after-decision gate."""
    def __init__(self, source):
        self.source = source
        self.finished_decision = threading.Event()

    def is_set(self):
        return self.source.is_set() or self.finished_decision.is_set()

    def set(self):
        self.finished_decision.set()


class ExistingStorage(LocalStorage):
    """Existing legacy storage API with a job-owned connection, without initialize.

    The context already owns/prepared the database. Opening a workspace must not
    seed, create or migrate an unknown business database as a side effect.
    """
    def __init__(self, path):
        self.db_path = Path(path).resolve()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path.as_uri() + '?mode=rw', uri=True)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute('PRAGMA foreign_keys=ON')


def local_path(value):
    # QML FileDialog returns a local file URL. Never fetch remote URLs.
    from PySide6.QtCore import QUrl
    url = QUrl(value)
    if url.isLocalFile():
        return Path(url.toLocalFile()).resolve()
    if url.scheme():
        raise ValueError('Only local files are accepted')
    return Path(value).expanduser().resolve()


class WorkspaceServices:
    def __init__(self, db_path, *, state_dir=None, model_root=None):
        self._temporary = tempfile.TemporaryDirectory(prefix='infrapilot-assistant-') if state_dir is None else None
        self.root = Path(state_dir or self._temporary.name).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path).resolve()
        self.state_path = self.root/'sessions.sqlite3'
        if self.state_path == self.db_path:
            raise ValueError('Assistant and business databases must be separate')
        self.artifact_root = self.root/'artifacts'
        self.model_root = model_root
        self._lock = threading.RLock()

    def __del__(self):
        temporary = getattr(self, '_temporary', None)
        if temporary is not None:
            temporary.cleanup()

    def _restore_query(self, store, storage, cancel):
        sessions = [s for s in store.list_sessions() if s['title'] == QUERY_TITLE]
        if not sessions: return {}
        sid = sessions[0]['id']; runs = store.list_runs(sid)
        result = {}
        for run in reversed(runs):
            if run['status'] != 'completed': continue
            ids = store.load_checkpoint(sid, run['id']).get('dataset_ids', [])
            if ids:
                data = store.load_dataset(sid, run['id'], ids[0])
                result = {'snapshot':data['snapshot'], 'full_snapshot':data, 'dataset_id':ids[0],
                          'query_session_id':sid, 'query_run_id':run['id']}
                break
        if not result: return {}
        for run in reversed(runs):
            if run['status'] != 'completed': continue
            for event in reversed(store.events(sid, run['id'])):
                if event['kind'] != 'workspace_report' or event['data']['dataset_id'] != result['dataset_id']:
                    continue
                context = self._context(store, storage, sid, run['id'], cancel)
                rows = []; text = ''
                try:
                    for ident in event['data']['artifact_ids']:
                        record = ArtifactService().resolve(ident, context)
                        item = self._artifact_view(record, sid, run['id'])
                        rows.append(item)
                        if item['kind'] == 'text':
                            text = Path(item['local_file']).read_text(encoding='utf-8')
                except (OSError, ValueError, KeyError):
                    result['artifact_error'] = '历史工件缺失或哈希不符，已阻止显示/打开；请重新生成。'
                    return result
                result.update(artifacts=rows, report_text=text, reported_dataset_id=result['dataset_id'])
                return result
        return result

    def _artifact_view(self, record, sid, run):
        artifact = record['payload']['artifact']
        path = (self.artifact_root/artifact['relative_path']).resolve()
        item = {**artifact, 'session_id':sid, 'run_id':run, 'local_file':str(path), 'url':path.as_uri(),
                'file_hash':record['payload']['files'][artifact['relative_path']]}
        if artifact['kind'] == 'chart':
            item['receipt_file'] = str(self.artifact_root/record['payload']['receipt_path'])
        return item

    def _selection(self, sid=None):
        path = self.root/'selection.json'
        if sid is not None:
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'session_id':sid}), encoding='utf-8')
            temporary.replace(path)
            return sid
        try:
            return json.loads(path.read_text(encoding='utf-8'))['session_id']
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _history(self, store, sid):
        runs = store.list_runs(sid)
        events = [event for run in runs for event in store.events(sid, run['id'])]
        pending = {}; preview = {}; receipt = {}
        for event in events:
            if event['kind'] == 'workspace_import_preview':
                preview = event['data']['batch']
                if event['data'].get('action_id'):
                    action = store.load_action(sid, event['data']['action_id'])
                    pending = action if action['result'] is None else {}
                    receipt = action['result'] or {}
            elif event['kind'] in ('workspace_confirmation', 'approval_result'):
                receipt = event['data']['result']
        active = store.active_run(sid)
        if active:
            state = store.load_checkpoint(sid, active['id']).get('orchestration', {})
            ident = state.get('pending_action_id')
            if ident:
                pending = store.load_action(sid, ident)
        ids = set(store.available_references(sid))
        for run in runs:
            checkpoint = store.load_checkpoint(sid, run['id'])
            ids.update(checkpoint.get('dataset_ids', []))
            state = checkpoint.get('orchestration', {})
            for artifact in state.get('artifacts', []):
                ident = artifact.get('id') if isinstance(artifact, dict) else artifact
                if isinstance(ident, str): ids.add(ident)
        evidence = []; artifacts = []
        for ident in sorted(ids):
            for run in runs:
                try:
                    record = store.load_record(sid, run['id'], ident)
                except ValueError:
                    continue
                evidence.append({k:record[k] for k in ('id','run_id','kind','content_hash','target_hash')})
                if record['kind'] == 'artifact':
                    try:
                        record = ArtifactService().resolve(ident, self._context(store, None, sid, run['id'], None))
                        artifacts.append(self._artifact_view(record, sid, run['id']))
                    except (OSError, ValueError):
                        evidence[-1]['file_status'] = 'missing_or_tampered'
                break
        return {'session_id':sid, 'sessions':[s for s in store.list_sessions() if s['title'] != QUERY_TITLE],
                'messages':store.history(sid), 'events':events, 'runs':runs,
                'evidence':evidence, 'assistant_artifacts':artifacts, 'pending_action':pending,
                'import_preview':preview, 'last_receipt':receipt,
                'run_status':(active or (runs[-1] if runs else {})).get('status', 'ready')}

    def _context(self, store, storage, sid, run, cancel, knowledge=None):
        return ToolContext(sid, run, InfraRepository(self.db_path), storage, store,
                           self.artifact_root, cancel, knowledge=knowledge)

    def perform(self, payload, cancel, progress, *, model=None):
        # One serial lane per runtime; stores are always closed in the worker.
        with self._lock:
            if cancel.is_set():
                return {}
            if payload['operation'] == 'model_status':
                from ui_qt.model_status import inspect_local_models
                return {'local_model_status': inspect_local_models(self.model_root)}
            with SessionStore(self.state_path) as store, closing(ExistingStorage(self.db_path)) as storage:
                operation = payload['operation']; sid = payload.get('session_id')
                if operation == 'initialize':
                    sessions = [s for s in store.list_sessions() if s['title'] != QUERY_TITLE]
                    sid = self._selection()
                    if sid not in {s['id'] for s in sessions}:
                        sid = sessions[-1]['id'] if sessions else store.create_session('工作会话 1')
                    self._selection(sid)
                    return {**self._history(store, sid), **self._restore_query(store, storage, cancel)}
                if operation == 'new_session':
                    sid = store.create_session(payload['title'] or '新工作会话')
                    self._selection(sid)
                    return self._history(store, sid)
                if operation == 'select_session':
                    store.list_runs(sid)  # Validate before recording selection.
                    self._selection(sid)
                    return self._history(store, sid)
                if operation == 'query':
                    return self._query(store, storage, payload, cancel)
                if operation == 'open_artifact':
                    context = self._context(store, storage, payload['artifact_session_id'], payload['artifact_run_id'], cancel)
                    record = ArtifactService().resolve(payload['artifact_id'], context)
                    return {'open_artifact_url':self._artifact_view(record, context.session_id, context.run_id)['url']}
                if operation == 'report':
                    return self._report(store, storage, payload, cancel)
                if operation == 'prepare_import':
                    return self._prepare_import(store, storage, sid, payload, cancel)
                if operation == 'confirm':
                    action = store.load_action(sid, payload['action_id'])
                    if action['payload_hash'] != payload['payload_hash']:
                        raise ValueError('Displayed action binding changed')
                    if cancel.is_set():
                        return self._history(store, sid)
                    state = store.load_checkpoint(sid, action['run_id']).get('orchestration')
                    if state:
                        # A trusted decision is still possible after reopening
                        # without a Key. Stop after its durable approval event,
                        # before any model step/counter, without a fake reply.
                        stop = cancel if model is not None else _DecisionCancellation(cancel)
                        if cancel.is_set(): stop.set()
                        def decision_event(event):
                            progress(event)
                            if model is None and event['kind'] == 'approval_result': stop.set()
                        with closing(KnowledgeService(self.root/'knowledge', model_root=self.model_root)) as knowledge:
                            service = MASService(model, store, InfraRepository(self.db_path), storage,
                                self.artifact_root, phase='extended', knowledge=knowledge)
                            result = service.resume(sid, action['id'], payload['approved'],
                                                    cancel_event=stop, on_event=decision_event)
                        output = self._history(store, sid); output['run_result'] = asdict(result)
                        if model is None:
                            output['notice'] = '已处理本次人工决定；模型未配置，后续模型步骤已停止。'
                        return output
                    result = ApprovalService(store, InfraRepository(self.db_path), storage,
                                             self.artifact_root).resolve(sid, action['id'], payload['approved'])
                    updated = store.load_action(sid, action['id'])
                    if updated['result'] is not None:
                        run = store.get_run(sid, action['run_id'])
                        if run['status'] in ('interrupted', 'awaiting_approval', 'needs_input'):
                            store.resume_run(sid, run['id'])
                            store.append_event(sid, run['id'], 'workspace_confirmation',
                                               {'action_id':action['id'], 'result':asdict(result)})
                            store.finish_run(sid, run['id'])
                    return self._history(store, sid)
                if operation == 'message':
                    if model is None:
                        raise ValueError('No model configured')
                    with closing(KnowledgeService(self.root/'knowledge', model_root=self.model_root)) as knowledge:
                        service = MASService(model, store, InfraRepository(self.db_path), storage,
                            self.artifact_root, phase='extended', knowledge=knowledge)
                        result = service.run(sid, payload['text'], cancel_event=cancel, on_event=progress)
                    output = self._history(store, sid); output['run_result'] = asdict(result)
                    return output
                if operation in ('knowledge_import', 'knowledge_search'):
                    with closing(KnowledgeService(self.root/'knowledge', model_root=self.model_root)) as knowledge:
                        if operation == 'knowledge_import':
                            metadata = json.loads(local_path(payload['metadata']).read_text(encoding='utf-8'))
                            receipt = knowledge.ingest(local_path(payload['path']), metadata=metadata)
                            return {'knowledge_receipt':receipt, 'knowledge_status':'已保存本地知识；搜索时报告实际检索模式'}
                        matches = knowledge.search(payload['query'], filters=json.loads(payload['filters']), top_k=5)
                        diagnostics = deepcopy(knowledge.last_diagnostics)
                        return {'knowledge_results':matches, 'knowledge_diagnostics':diagnostics,
                                'knowledge_status':json.dumps(diagnostics, ensure_ascii=False)}
                raise ValueError('Unknown local workspace operation')

    def _query(self, store, storage, payload, cancel):
        sessions = [s for s in store.list_sessions() if s['title'] == QUERY_TITLE]
        sid = sessions[0]['id'] if sessions else store.create_session(QUERY_TITLE)
        # A cancelled read has no resumable model work. Finish only our own
        # standalone read run, never an assistant or pending confirmation run.
        active = store.active_run(sid)
        if active:
            store.resume_run(sid, active['id']); store.finish_run(sid, active['id'], status='cancelled')
        run = store.start_run(sid)
        registry = ToolRegistry(); register_business_tools(registry, phase='extended')
        query = QuerySpec('assets', filters=payload['filters'],
            group_by=['id', 'name', 'asset_type', 'source_id', 'external_id', 'crs'],
            aggregates={'asset_count':{'function':'count','field':'*'}},
            order_by=['name','id'], limit=min(payload['limit'], 100))
        result = registry.invoke('sql', ToolCall('query:'+uuid4().hex, 'query_data', query.to_dict()),
                                 self._context(store, storage, sid, run, cancel))
        if not result.ok:
            store.finish_run(sid, run, status='failed')
            raise ValueError('Business schema or query unavailable')
        ident = result.data['dataset_id']
        data = store.load_dataset(sid, run, ident)
        store.save_checkpoint(sid, run, {'dataset_ids':[ident]})
        store.finish_run(sid, run, status='cancelled' if cancel.is_set() else 'completed')
        return {'snapshot':data['snapshot'], 'full_snapshot':data, 'dataset_id':ident,
                'query_session_id':sid, 'query_run_id':run}

    def _prepare_import(self, store, storage, sid, payload, cancel):
        repo = InfraRepository(self.db_path)
        if store.active_run(sid):
            raise ValueError('Finish or reject the current session action first')
        path = local_path(payload['path'])
        if payload.get('mapping'):
            batch = prepare_ltpp(path, json.loads(local_path(payload['mapping']).read_text(encoding='utf-8')))
        else:
            raw = json.loads(path.read_text(encoding='utf-8'))
            batch = ImportBatch(**raw)
            if not batch.id or batch.content_hash != batch.computed_hash():
                raise ValueError('Prepared ImportBatch hash mismatch')
        batch = replace(batch, target_snapshot_hash=repo.snapshot_hash())
        if cancel.is_set():
            return self._history(store, sid)
        run = store.start_run(sid)
        ident = store.register_record(sid, run, 'import_preview', batch.to_dict(), target_hash=batch.target_snapshot_hash)
        action = None
        if not batch.errors:
            action = ApprovalService(store, repo, storage, self.artifact_root).propose(
                sid, run, 'import_batch', {'record_id':ident}, batch.target_snapshot_hash)
        store.append_event(sid, run, 'workspace_import_preview', {'path':str(path), 'batch':batch.to_dict(),
            'record_id':ident, 'action_id':action.id if action else None, 'business_path':str(self.db_path)})
        if action:
            store.pause_run(sid, run, status='awaiting_approval')
        else:
            store.finish_run(sid, run)
        return self._history(store, sid)

    def _report(self, store, storage, payload, cancel):
        sid = payload['query_session_id']; origin = payload['query_run_id']; ident = payload['dataset_id']
        store.load_dataset(sid, origin, ident)  # Exact original ownership first.
        if cancel.is_set(): return {}
        run = store.start_run(sid)
        status = 'failed'
        try:
            store.allow_reference(sid, run, ident)
            context = self._context(store, storage, sid, run, cancel)
            artifacts = ArtifactService()
            if cancel.is_set(): raise _ReportCancelled()
            chart = artifacts.chart(ident, {'type':'bar', 'x':'asset_type', 'y':'asset_count',
                                           'aggregation':'sum', 'title':'资产数量（完整筛选范围）'}, context)
            # A complete atomic chart may remain. Cancellation never launches
            # the next report stage, rolls back bytes, or replays partial work.
            if cancel.is_set(): raise _ReportCancelled()
            reports = artifacts.report('资产来源与查询证据报告', [], [ident, chart.id], context)
            rows = []; report_text = ''
            for artifact in [chart] + reports:
                if cancel.is_set(): raise _ReportCancelled()
                record = artifacts.resolve(artifact.id, context)
                item = self._artifact_view(record, sid, run)
                if artifact.kind == 'text':
                    report_text = Path(item['local_file']).read_text(encoding='utf-8')
                rows.append(item)
            if cancel.is_set(): raise _ReportCancelled()
            store.append_event(sid, run, 'workspace_report', {'dataset_id':ident, 'artifact_ids':[a['id'] for a in rows]})
            status = 'completed'
            return {'artifacts':rows, 'report_text':report_text, 'reported_dataset_id':ident}
        except _ReportCancelled:
            status = 'cancelled'
            return {}
        finally:
            # Only this newly acquired read-only artifact run is finalized.
            # Output errors release its slot for a fresh explicitly requested
            # attempt using the same immutable dataset; no business/agent run
            # is resumed, and no completed artifact operation is auto-replayed.
            store.finish_run(sid, run, status='cancelled' if cancel.is_set() else status)
