"""T15 real local workflow tests; all business writes use disposable SQLite."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtGui import QGuiApplication
from services.app_context import AppContext
from services.storage import LocalStorage
from services.infra.contracts import QuerySpec
from services.infra.imports import generate_demo
from services.infra.repository import InfraRepository
from services.mas.session_store import SessionStore
from test_mas_core import Script, reply, proposal, review, end
from services.mas.contracts import ToolCall

APP = QGuiApplication.instance() or QGuiApplication([])
ROOT = Path(__file__).resolve().parents[1]


def spin(predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        APP.processEvents(); time.sleep(.005)
    assert predicate(), 'Qt workflow condition did not arrive'


class WorkspaceFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.storage = LocalStorage(self.root / 'business.db')
        self.repo = InfraRepository(self.storage.db_path); self.repo.migrate()
        batch = generate_demo(42, 123)
        self.repo.apply_import(batch, operation_id='seed', expected_hash=self.repo.snapshot_hash())
        self.context = AppContext(self.storage, None, None)
        self.controllers = []

    def tearDown(self):
        for c in self.controllers: c.close(wait=True)
        self.storage.close(); self.temp.cleanup()

    def controller(self, **kw):
        from ui_qt.controllers.workspace import WorkspaceController
        self.assertTrue(hasattr(WorkspaceController, 'initialize'), 'T15 workflow interface missing')
        c = WorkspaceController(self.context, state_dir=self.root / 'assistant', **kw)
        self.controllers.append(c)
        c.initialize(); spin(lambda: not c.operationBusy)
        self.assertTrue(c.sessionId, c.operationError)
        return c

    def prepare(self, c, seed=95):
        path = self.root / ('batch-%s.json' % seed)
        path.write_text(json.dumps(generate_demo(seed, 3).to_dict()), encoding='utf-8')
        before = self.repo.snapshot_hash()
        c.prepareImport(str(path), '')
        spin(lambda: not c.operationBusy)
        self.assertEqual(self.repo.snapshot_hash(), before)
        self.assertTrue(c.pendingAction, c.operationError)
        return c.pendingAction

    def confirm(self, c, action, approved=True):
        c.confirmAction(action['id'], action['payload_hash'], approved)
        spin(lambda: not c.operationBusy)

    def test_full_query_and_artifacts_share_immutable_complete_rows(self):
        c = self.controller(preview_limit=2)
        before = self.repo.snapshot_hash()
        c.refresh('all'); spin(lambda: not c.busy)
        self.assertEqual((c.totalCount, c.returnedCount), (123, 2))
        self.assertEqual(len(c.fullSnapshot['full_rows']), 123)
        self.assertEqual(len(c.fullSnapshot['result_rows']), 123)
        dataset = c.datasetId
        detached = c.fullSnapshot; detached['full_rows'].clear()
        c.generateReport(); spin(lambda: not c.operationBusy)
        self.assertEqual({a['kind'] for a in c.artifacts}, {'chart', 'markdown', 'text'})
        chart = next(a for a in c.artifacts if a['kind'] == 'chart')
        self.assertEqual(chart['dataset_hash'], c.snapshotHash)
        receipt = json.loads(Path(chart['receipt_file']).read_text())
        self.assertEqual(receipt['source_row_count'], 123)
        self.assertEqual(sum(receipt['data']['values']), 123)
        self.assertIn(dataset, chart['source_ids'])
        self.assertEqual(self.repo.snapshot_hash(), before)
        self.assertIn('123', c.reportText)
        self.assertEqual(c.sourceCounts, {'simulated': 123})

    def test_import_is_preview_then_bound_explicit_once_only_confirmation(self):
        c = self.controller(); action = self.prepare(c)
        self.assertEqual(action['business_path'], str(self.storage.db_path.resolve()))
        self.assertEqual(action['payload']['batch']['source']['kind'], 'simulated')
        self.assertTrue(action['expected_hash'])
        c.confirmAction(action['id'], 'forged', True)
        self.assertFalse(c.operationBusy)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        c.confirmAction(action['id'], action['payload_hash'], True)
        c.confirmAction(action['id'], action['payload_hash'], True)
        spin(lambda: not c.operationBusy)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 126)
        self.assertEqual(c.lastReceipt['data']['state'], 'committed')
        self.confirm(c, action)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 126)
        with sqlite3.connect(self.storage.db_path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_operations WHERE operation_id=?',
                                         (action['operation_id'],)).fetchone()[0], 1)

    def test_close_reopen_pending_preview_never_executes_without_click(self):
        c = self.controller(); action = self.prepare(c); sid = c.sessionId
        c.close(wait=True)
        reopened = self.controller()
        self.assertEqual(reopened.sessionId, sid)
        self.assertEqual(reopened.pendingAction['id'], action['id'])
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        self.confirm(reopened, action, False)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        self.assertEqual(reopened.lastReceipt['error'], 'approval_denied')
        self.confirm(reopened, action, True)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)

    def test_stale_preview_requires_new_preview_and_new_confirmation(self):
        c = self.controller(); action = self.prepare(c)
        self.storage.set_setting('test_change', 'stale')
        self.confirm(c, action)
        self.assertEqual(c.lastReceipt['error'], 'stale_preview')
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        new = self.prepare(c)
        self.assertNotEqual(new['id'], action['id'])
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        self.confirm(c, new)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 126)

    def test_existing_ltpp_csv_mapping_preview_retains_errors_and_source(self):
        c = self.controller()
        bad = self.root/'row-error.csv'
        bad.write_text((ROOT/'tests/fixtures/infra/synthetic_ltpp_export.csv').read_text() + 'bad,SYNTHETIC-B,invalid-date,2,m/km,Crack,low\n')
        c.prepareImport(str(bad),
                        str(ROOT/'tests/fixtures/infra/synthetic_ltpp_mapping.json'))
        spin(lambda: not c.operationBusy)
        self.assertEqual(c.importPreview['source']['kind'], 'simulated')
        self.assertTrue(c.importPreview['errors'])
        self.assertFalse(c.pendingAction)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)

    def test_sessions_model_tools_evidence_and_history_reopen(self):
        call = ToolCall('workspace-native-query', 'query_data', {'entity':'assets','limit':2})
        model = Script([('reasoning',reply(proposal(arguments=call.arguments))), review(),
                        ('sql',reply(None,[call]))] + end())
        c = self.controller(model=model)
        self.assertIn('mock', c.modelStatus.lower())
        sid = c.sessionId; c.sendMessage('查询资产并说明依据')
        spin(lambda: not c.operationBusy)
        self.assertEqual(c.runStatus, 'completed')
        self.assertTrue(any(m['message'].get('tool_call_id') == call.id for m in c.messages))
        self.assertTrue(c.events); self.assertTrue(c.evidence)
        with SessionStore(self.root/'assistant'/'sessions.sqlite3') as store:
            run = store.list_runs(sid)[-1]
            self.assertEqual(store.load_checkpoint(sid, run['id'])['orchestration']['agent_phase'], 'extended')
        c.close(wait=True)
        c = self.controller()
        self.assertEqual(c.sessionId, sid)
        self.assertTrue(c.messages)
        c.newSession('第二会话'); spin(lambda: not c.operationBusy)
        self.assertNotEqual(c.sessionId, sid)
        c.selectSession(sid); spin(lambda: not c.operationBusy)
        self.assertTrue(c.messages)

    def test_model_generated_report_is_resolved_from_ids_and_shown_after_reopen(self):
        query = ToolCall('native-dataset', 'query_data', {'entity':'assets','limit':1})
        report_args = {}
        def report_plan(role, messages, tools):
            observed = [json.loads(m['content']) for m in messages if m['role']=='user'
                        and '"event":"observation"' in m.get('content','')][-1]
            report_args.update(title='本地证据报告', sections=[], source_ids=[observed['result']['data']['dataset_id']])
            return reply(proposal('document','write_report', report_args))
        def report_call(role, messages, tools):
            self.assertEqual(role, 'document')
            return reply(None, [ToolCall('native-report','write_report', report_args)])
        c = self.controller(model=Script([('reasoning',reply(proposal(arguments=query.arguments))), review(),
            ('sql',reply(None,[query])), report_plan, review(), report_call] + end()))
        c.sendMessage('查询资产并生成报告'); spin(lambda: not c.operationBusy)
        self.assertEqual(c.runStatus, 'completed')
        self.assertTrue(hasattr(c, 'assistantArtifacts'), 'assistant artifact presentation missing')
        self.assertEqual({a['kind'] for a in c.assistantArtifacts}, {'markdown','text'})
        self.assertTrue(all(e['content_hash'] for e in c.evidence))
        c.close(wait=True)
        reopened = self.controller()
        self.assertEqual({a['id'] for a in reopened.assistantArtifacts}, {a['id'] for a in c.assistantArtifacts})

    def test_reopened_model_action_can_be_denied_without_a_key_or_model_call(self):
        from dataclasses import replace
        c = self.controller()
        with SessionStore(self.root/'assistant'/'sessions.sqlite3') as store:
            run = store.start_run(c.sessionId)
            batch = replace(generate_demo(137, 3), target_snapshot_hash=self.repo.snapshot_hash())
            ident = store.register_record(c.sessionId, run, 'import_preview', batch.to_dict(),
                                          target_hash=batch.target_snapshot_hash)
            store.finish_run(c.sessionId, run)
        args = {'command':'import_batch','record_id':ident}
        c.setModel(Script([('reasoning',reply(proposal('leader','propose_action',args))), review(),
                           ('leader',reply(None,[ToolCall('request-import','propose_action',args)]))]))
        c.sendMessage('请准备这次导入'); spin(lambda: not c.operationBusy)
        self.assertEqual(c.runStatus, 'awaiting_approval')
        action = c.pendingAction
        c.close(wait=True)
        reopened = self.controller()
        self.assertIn('未配置', reopened.modelStatus)
        self.confirm(reopened, action, False)
        self.assertEqual(reopened.lastReceipt.get('error'), 'approval_denied')
        self.assertFalse(reopened.pendingAction)
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
        with SessionStore(self.root/'assistant'/'sessions.sqlite3') as store:
            self.assertEqual(store.get_run(c.sessionId, action['run_id'])['model_calls'], 3)

    def test_missing_model_is_unavailable_without_fake_answer(self):
        c = self.controller()
        self.assertIn('未配置', c.modelStatus)
        c.sendMessage('请查询')
        self.assertFalse(c.operationBusy)
        self.assertFalse(c.messages)
        self.assertIn('未配置', c.operationError)

    def test_cancel_close_inflight_model_does_not_use_closed_context_connection(self):
        entered = threading.Event(); release = threading.Event()
        def waiting(role, messages, tools):
            entered.set(); release.wait(5)
            return reply(proposal(next_action='final_answer', member='leader', tool='', arguments={}))
        model = Script([waiting])
        c = self.controller(model=model)
        c.sendMessage('查询'); spin(entered.is_set)
        c.cancelOperation(); c.close()
        self.storage.close()
        release.set(); c.close(wait=True)
        with SessionStore(self.root/'assistant'/'sessions.sqlite3') as store:
            self.assertEqual(store.list_runs(c.sessionId)[-1]['status'], 'cancelled')

    def test_local_knowledge_ingest_search_discloses_fallback_and_evidence(self):
        c = self.controller()
        text = self.root/'local-note.txt'; text.write_text('道路检查采用人工检查。道路检查记录现场状态。', encoding='utf-8')
        meta = self.root/'metadata.json'
        meta.write_text(json.dumps({'document_id':'local-fixture','standard_id':'TEST','code':'TEST','edition':'2026',
            'title':'本地模拟知识','source_uri':'urn:local:fixture','source_kind':'fixture','is_fixture':True,
            'applicability':{'asset_type':'road'}}), encoding='utf-8')
        c.importKnowledge(str(text), str(meta)); spin(lambda: not c.operationBusy)
        self.assertFalse(c.operationError)
        c.searchKnowledge('道路检查', '{}'); spin(lambda: not c.operationBusy)
        self.assertIn('bm25_only', c.knowledgeStatus)
        self.assertTrue(c.knowledgeResults)
        self.assertTrue(c.knowledgeResults[0]['hash'])
        self.assertIn('retrieval_mode：bm25_only', c.knowledgeSummary)
        self.assertIn('降级：是', c.knowledgeSummary)
        self.assertIn('结果：' + str(len(c.knowledgeResults)), c.knowledgeSummary)
        self.assertEqual(json.loads(c.knowledgeDiagnosticsText), json.loads(c.knowledgeStatus))
        c.searchKnowledge('道路检查', '{"document_id":"missing"}'); spin(lambda: not c.operationBusy)
        self.assertFalse(c.knowledgeResults)
        self.assertNotIn('retrieval_mode', json.loads(c.knowledgeStatus))
        self.assertIn('retrieval_mode：未执行', c.knowledgeSummary)
        self.assertIn('结果：0', c.knowledgeSummary)

    def test_qml_exposes_workflow_controls_and_confirmation_is_separate(self):
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, QUrl
        c = self.controller()
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty('workspaceController', c)
        engine.rootContext().setContextProperty('mapController', c.mapController)
        engine.rootContext().setContextProperty('assetDetailsController', c.detailsController)
        engine.load(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/Main.qml')))
        self.assertTrue(engine.rootObjects())
        window = engine.rootObjects()[0]
        try:
            for name in ('assistantSendButton', 'importFileButton', 'prepareImportButton',
                         'openApprovalButton', 'approvalConfirmButton', 'generateReportButton',
                         'knowledgeSearchButton', 'workspaceSettingsButton'):
                self.assertIsNotNone(window.findChild(QObject, name), name)
        finally:
            import shiboken6
            window.close(); shiboken6.delete(engine); APP.processEvents()

    def test_reopen_restores_snapshot_and_verified_report_files(self):
        c = self.controller(preview_limit=2)
        c.refresh('bridge'); spin(lambda: not c.busy)
        ident = c.datasetId
        c.generateReport(); spin(lambda: not c.operationBusy)
        self.assertEqual(len(c.artifacts), 3)
        c.close(wait=True)
        reopened = self.controller(preview_limit=2)
        self.assertEqual(reopened.datasetId, ident)
        self.assertEqual(reopened.totalCount, 41)
        self.assertEqual(reopened.fullSnapshot['query']['filters'], {'asset_type':'bridge'})
        self.assertEqual(len(reopened.artifacts), 3)
        self.assertTrue(reopened.reportText)

    def test_settings_signal_and_model_provider_are_evaluated_on_ui_thread(self):
        from PySide6.QtCore import QThread
        models = [None]
        calls = []
        def provider():
            calls.append(QThread.currentThread() == APP.thread())
            return models[0]
        c = self.controller(model_provider=provider)
        requested = []; c.settingsRequested.connect(lambda: requested.append(True))
        c.openSettings(); self.assertEqual(requested, [True])
        models[0] = Script(end())
        c.sendMessage('你好'); spin(lambda: not c.operationBusy)
        self.assertEqual(c.runStatus, 'completed')
        self.assertTrue(all(calls))
        self.assertIn('mock', c.modelStatus)

    def test_qml_confirmation_cancel_then_confirm_is_bound_and_once_only(self):
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, QUrl, QPoint, Qt
        from PySide6.QtTest import QTest
        import shiboken6
        c = self.controller()
        engine = QQmlApplicationEngine(); engine.rootContext().setContextProperty('workspaceController', c)
        engine.rootContext().setContextProperty('mapController', c.mapController)
        engine.rootContext().setContextProperty('assetDetailsController', c.detailsController)
        engine.load(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/Main.qml')))
        self.assertTrue(engine.rootObjects()); window = engine.rootObjects()[0]
        try:
            spin(lambda: not c.operationBusy and not c.busy)
            self.prepare(c)
            pages = window.findChild(QObject, 'workspacePages'); pages.setProperty('currentIndex', 2)
            APP.processEvents()
            def click(name):
                item = window.findChild(QObject, name)
                self.assertIsNotNone(item, name)
                center = item.mapToScene(item.boundingRect().center())
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
                APP.processEvents()
            click('openApprovalButton')
            dialog = window.findChild(QObject, 'workspaceApprovalDialog')
            spin(lambda: dialog.property('opened'))
            click('approvalCancelButton'); spin(lambda: not dialog.property('visible'))
            self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 123)
            self.assertTrue(c.pendingAction)
            click('openApprovalButton'); spin(lambda: dialog.property('opened'))
            click('approvalConfirmButton')
            spin(lambda: not c.operationBusy)
            self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 126)
        finally:
            window.close(); shiboken6.delete(engine); APP.processEvents()

    def test_artifact_open_rechecks_registered_hash_and_never_accepts_a_path(self):
        from unittest.mock import patch
        c = self.controller(); c.refresh('all'); spin(lambda: not c.busy)
        c.generateReport(); spin(lambda: not c.operationBusy)
        item = next(a for a in c.artifacts if a['kind'] == 'text')
        self.assertTrue(hasattr(c, 'openArtifact'), 'verified artifact open entrypoint missing')
        with patch('PySide6.QtGui.QDesktopServices.openUrl', return_value=True) as opened:
            c.openArtifact('/tmp/model-invented-path.txt')
            self.assertFalse(c.operationBusy); opened.assert_not_called()
            Path(item['local_file']).write_text('changed bytes', encoding='utf-8')
            c.openArtifact(item['id']); spin(lambda: not c.operationBusy)
            opened.assert_not_called(); self.assertTrue(c.operationError)
        c.close(wait=True)
        reopened = self.controller()
        self.assertFalse(reopened.artifacts)
        self.assertIn('哈希', reopened.operationError)

    def _check_report_stop_after_chart(self, *, close_window):
        from unittest.mock import patch
        from services.mas.artifacts import ArtifactService
        from ui_qt.workspace_services import QUERY_TITLE
        c = self.controller(); spin(lambda: not c.busy)
        dataset = c.datasetId
        entered = threading.Event(); release = threading.Event(); reports_started = []
        actual_chart, actual_report = ArtifactService.chart, ArtifactService.report
        def blocked_chart(*args, **kwargs):
            chart = actual_chart(*args, **kwargs)
            entered.set(); release.wait(5)
            return chart
        def tracked_report(*args, **kwargs):
            reports_started.append(True)
            return actual_report(*args, **kwargs)
        try:
            with patch.object(ArtifactService, 'chart', blocked_chart), patch.object(ArtifactService, 'report', tracked_report):
                c.generateReport(); spin(entered.is_set)
                if close_window: c.close()
                else: c.cancelOperation()
                release.set(); c.close(wait=True)
        finally:
            release.set()
        self.assertEqual(reports_started, [], 'Cancellation must stop the next report stage')
        self.assertEqual(len(list((self.root/'assistant/artifacts').rglob('*.png'))), 1,
                         'The atomically completed chart may remain')
        self.assertFalse(list((self.root/'assistant/artifacts').rglob('*.md')))
        with SessionStore(self.root/'assistant/sessions.sqlite3') as store:
            sid = next(s['id'] for s in store.list_sessions() if s['title'] == QUERY_TITLE)
            self.assertIsNone(store.active_run(sid))
            self.assertEqual(store.list_runs(sid)[-1]['status'], 'cancelled')
        reopened = self.controller()
        self.assertEqual(reopened.datasetId, dataset)
        self.assertFalse(reopened.artifacts, 'Reopening must not replay a cancelled report')
        self.assertFalse(list((self.root/'assistant/artifacts').rglob('*.md')))
        reopened.generateReport(); spin(lambda: not reopened.operationBusy)
        self.assertEqual(len(reopened.artifacts), 3, reopened.operationError)

    def test_report_cancel_during_chart_stops_later_stages_and_does_not_replay(self):
        self._check_report_stop_after_chart(close_window=False)

    def test_report_close_during_chart_stops_later_stages_and_does_not_replay(self):
        self._check_report_stop_after_chart(close_window=True)

    def _check_transient_report_failure_retry(self, stage):
        from unittest.mock import patch
        from services.mas.artifacts import ArtifactService
        from ui_qt.workspace_services import QUERY_TITLE
        c = self.controller(); spin(lambda: not c.busy)
        dataset = c.datasetId
        with patch.object(ArtifactService, stage, side_effect=OSError('temporary output failure')):
            c.generateReport(); spin(lambda: not c.operationBusy)
        self.assertTrue(c.operationError)
        self.assertEqual(c.datasetId, dataset)
        with SessionStore(self.root/'assistant/sessions.sqlite3') as store:
            sid = next(s['id'] for s in store.list_sessions() if s['title'] == QUERY_TITLE)
            self.assertIsNone(store.active_run(sid), 'Failed local report must release its own run')
            self.assertEqual(store.list_runs(sid)[-1]['status'], 'failed')
        c.generateReport(); spin(lambda: not c.operationBusy)
        self.assertEqual(c.datasetId, dataset)
        self.assertEqual(len(c.artifacts), 3, c.operationError)

    def test_report_can_retry_transient_chart_failure_without_querying_again(self):
        self._check_transient_report_failure_retry('chart')

    def test_report_can_retry_transient_report_failure_without_querying_again(self):
        self._check_transient_report_failure_retry('report')

    def test_report_real_artifacts_have_readable_scrollable_regions_at_minimum_size(self):
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, QUrl, QPoint, QPointF, Qt
        from PySide6.QtQuick import QQuickItem
        from PySide6.QtTest import QTest
        from unittest.mock import patch
        from ui_qt.controllers.workspace import WorkspaceController
        import shiboken6
        # Real registered files under long paths, not synthesized view records.
        state = self.root.joinpath(*('long-local-evidence-' + 'x' * 70 for _ in range(4)))
        c = WorkspaceController(self.context, state_dir=state)
        self.controllers.append(c); c.initialize()
        spin(lambda: not c.operationBusy and not c.busy and bool(c.datasetId))
        c.generateReport(); spin(lambda: not c.operationBusy)
        self.assertEqual(len(c.artifacts), 3, c.operationError)
        self.assertGreater(len(c.reportText), 3000)
        engine = QQmlApplicationEngine(); engine.rootContext().setContextProperty('workspaceController', c)
        engine.rootContext().setContextProperty('mapController', c.mapController)
        engine.rootContext().setContextProperty('assetDetailsController', c.detailsController)
        engine.load(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/Main.qml')))
        self.assertTrue(engine.rootObjects()); window = engine.rootObjects()[0]
        try:
            spin(lambda: not c.operationBusy and not c.busy)
            window.findChild(QObject, 'workspacePages').setProperty('currentIndex', 3)
            def click(item):
                p = item.mapToScene(item.boundingRect().center())
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))
                QTest.qWait(30)
            for width, height in ((1000, 700), (1180, 812), (1280, 860)):
                with self.subTest(width=width, height=height):
                    window.resize(width, height); QTest.qWait(50)
                    reader = next(item for item in window.findChildren(QQuickItem)
                        if item.metaObject().className().startswith('WorkspaceText') and item.property('text') == c.reportText)
                    self.assertGreaterEqual(reader.height(), 220, 'Actual report text must retain a readable viewport')
                    self.assertGreaterEqual(reader.mapToScene(QPointF()).y(), 0)
                    self.assertLessEqual(reader.mapToScene(QPointF(0, reader.height())).y(), height)
                    flick = reader.property('contentItem')
                    self.assertGreater(flick.property('contentHeight'), reader.height())
                    flick.setProperty('contentY', 0); APP.processEvents()
                    QTest.wheelEvent(window, reader.mapToScene(reader.boundingRect().center()), QPoint(0, -120))
                    QTest.qWait(50)
                    self.assertGreater(flick.property('contentY'), 0, 'The report must respond to an actual wheel event')
                    flick.setProperty('contentY', flick.property('contentHeight') - flick.property('height'))
                    APP.processEvents()
                    self.assertTrue(flick.property('atYEnd'), 'The end of the actual report must be reachable')
            window.resize(1000, 700); QTest.qWait(50)
            chart_tab = window.findChild(QObject, 'reportChartTab'); self.assertIsNotNone(chart_tab)
            click(chart_tab)
            chart = window.findChild(QQuickItem, 'reportChart')
            self.assertGreaterEqual(chart.height(), 220)
            self.assertTrue(chart.isVisible())
            self.assertTrue(chart.property('source').isLocalFile())
            files_tab = window.findChild(QObject, 'reportFilesTab'); self.assertIsNotNone(files_tab)
            click(files_tab)
            scroll = window.findChild(QQuickItem, 'reportArtifactScroll')
            content = window.findChild(QQuickItem, 'reportArtifactContent')
            self.assertGreater(scroll.property('contentHeight'), scroll.property('availableHeight'))
            flick = scroll.property('contentItem')
            def visual_items(item):
                yield item
                for child in item.childItems(): yield from visual_items(child)
            buttons = [item for item in visual_items(window.contentItem())
                       if item.objectName().startswith('openReportArtifact-')]
            self.assertEqual(len(buttons), 3)
            with patch('PySide6.QtGui.QDesktopServices.openUrl', return_value=True) as opened:
                for button in buttons:
                    bottom = button.mapToItem(content, QPointF(0, button.height())).y()
                    flick.setProperty('contentY', max(0, min(bottom-scroll.property('availableHeight'),
                        scroll.property('contentHeight')-scroll.property('availableHeight'))))
                    QTest.qWait(30)
                    self.assertGreaterEqual(button.mapToScene(QPointF()).y(), scroll.mapToScene(QPointF()).y())
                    self.assertLessEqual(button.mapToScene(QPointF(0, button.height())).y(), window.height())
                    click(button); spin(lambda: not c.operationBusy)
                self.assertEqual(opened.call_count, 3, 'Each real long-path artifact must remain clickable')
        finally:
            window.close(); shiboken6.delete(engine); APP.processEvents()

    def test_report_page_cancel_button_stops_subsequent_report_stage(self):
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, QUrl, QPoint, Qt
        from PySide6.QtTest import QTest
        from services.mas.artifacts import ArtifactService
        from unittest.mock import patch
        import shiboken6
        c = self.controller(); spin(lambda: not c.busy)
        engine = QQmlApplicationEngine(); engine.rootContext().setContextProperty('workspaceController', c)
        engine.rootContext().setContextProperty('mapController', c.mapController)
        engine.rootContext().setContextProperty('assetDetailsController', c.detailsController)
        engine.load(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/Main.qml')))
        self.assertTrue(engine.rootObjects()); window = engine.rootObjects()[0]
        entered = threading.Event(); release = threading.Event()
        actual_chart = ArtifactService.chart
        def waiting_chart(*args, **kwargs):
            result = actual_chart(*args, **kwargs); entered.set(); release.wait(5); return result
        try:
            spin(lambda: not c.operationBusy and not c.busy)
            window.resize(1000, 700)
            window.findChild(QObject, 'workspacePages').setProperty('currentIndex', 3)
            with patch.object(ArtifactService, 'chart', waiting_chart), patch.object(ArtifactService, 'report') as reports:
                c.generateReport(); spin(entered.is_set); QTest.qWait(30)
                button = window.findChild(QObject, 'cancelReportButton')
                self.assertIsNotNone(button, 'Report page must expose cancellation without navigating away')
                self.assertTrue(button.property('enabled'))
                center = button.mapToScene(button.boundingRect().center())
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
                APP.processEvents(); self.assertFalse(c.operationBusy)
                release.set(); c.close(wait=True); reports.assert_not_called()
        finally:
            release.set(); c.close(wait=True)
            window.close(); shiboken6.delete(engine); APP.processEvents()

    def test_knowledge_summary_is_short_preserves_modes_and_full_diagnostics(self):
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QObject, QUrl, QPoint, Qt
        from PySide6.QtTest import QTest
        import shiboken6
        c = self.controller(); spin(lambda: not c.busy)
        self.assertTrue(hasattr(c, 'knowledgeSummary'), 'Concise retrieval summary missing')
        self.assertIn('尚未检索', c.knowledgeSummary)
        # Presentation contracts only: no fake model invocation or success claim.
        for mode, degradation, expected in (('bm25_only', ['Embedding unavailable'], '是'),
                ('hybrid_no_reranker', ['Reranker unavailable'], '是'), ('hybrid_reranked', [], '否'),
                (None, [], '未判定')):
            with self.subTest(mode=mode):
                diagnostics = {'degradation':degradation, 'reason':'ok' if mode else 'no_documents_match_filters',
                               'trace':['diagnostic evidence ' * 20] * 60}
                if mode: diagnostics['retrieval_mode'] = mode
                results = [{'hash':'evidence-hash'}] if mode else []
                c._succeeded('operation', {'knowledge_results':results, 'knowledge_diagnostics':diagnostics,
                                           'knowledge_status':json.dumps(diagnostics, ensure_ascii=False)})
                self.assertIn(mode or '未执行', c.knowledgeSummary)
                self.assertIn('降级：' + expected, c.knowledgeSummary)
                self.assertIn('结果：' + str(len(results)), c.knowledgeSummary)
                self.assertLess(len(c.knowledgeSummary), 100)
                self.assertEqual(json.loads(c.knowledgeStatus), diagnostics)
                self.assertEqual(json.loads(c.knowledgeDiagnosticsText), diagnostics)
        engine = QQmlApplicationEngine(); engine.rootContext().setContextProperty('workspaceController', c)
        engine.rootContext().setContextProperty('mapController', c.mapController)
        engine.rootContext().setContextProperty('assetDetailsController', c.detailsController)
        engine.load(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/Main.qml')))
        self.assertTrue(engine.rootObjects()); window = engine.rootObjects()[0]
        try:
            spin(lambda: not c.operationBusy and not c.busy)
            window.resize(1000, 700)
            window.findChild(QObject, 'workspacePages').setProperty('currentIndex', 4); QTest.qWait(50)
            summary = window.findChild(QObject, 'knowledgeSummary')
            self.assertEqual(summary.property('text'), c.knowledgeSummary)
            self.assertLessEqual(summary.property('height'), 56)
            results = window.findChild(QObject, 'knowledgeResults')
            self.assertGreaterEqual(results.property('height'), 220)
            button = window.findChild(QObject, 'knowledgeDiagnosticsButton')
            center = button.mapToScene(button.boundingRect().center())
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(center.x()), round(center.y())))
            dialog = window.findChild(QObject, 'knowledgeDiagnosticsDialog')
            spin(lambda: dialog.property('opened'))
            detail = window.findChild(QObject, 'knowledgeDiagnosticsText')
            self.assertEqual(json.loads(detail.property('text')), diagnostics)
            self.assertGreaterEqual(detail.property('height'), 220)
            flick = detail.property('contentItem')
            self.assertGreater(flick.property('contentHeight'), detail.property('height'))
            flick.setProperty('contentY', flick.property('contentHeight')-flick.property('height'))
            APP.processEvents(); self.assertTrue(flick.property('atYEnd'))
            notice = '已保存本地知识；搜索时报告实际检索模式'
            c._succeeded('operation', {'knowledge_status':notice})
            self.assertEqual(json.loads(c.knowledgeDiagnosticsText), diagnostics)
            status = window.findChild(QObject, 'knowledgeNotice')
            self.assertIsNotNone(status, 'Knowledge import success must remain visible')
            self.assertEqual(status.property('text'), notice)
        finally:
            window.close(); shiboken6.delete(engine); APP.processEvents()

    def test_session_read_apis_detach_and_enforce_scope(self):
        with SessionStore(self.root/'state.db') as store:
            self.assertTrue(hasattr(store, 'list_sessions'), 'read-only session listing missing')
            sid = store.create_session('workspace'); run = store.start_run(sid)
            self.assertEqual(store.list_sessions()[0]['id'], sid)
            self.assertEqual(store.list_runs(sid)[0]['id'], run)
            detached = store.list_sessions(); detached[0]['title'] = 'changed'
            self.assertEqual(store.list_sessions()[0]['title'], 'workspace')
            with self.assertRaises(ValueError): store.list_runs('unknown')


if __name__ == '__main__': unittest.main()
