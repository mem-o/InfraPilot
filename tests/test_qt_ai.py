"""T9 contracts: disposable SQLite, synthetic credentials, and mocked HTTP only."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import gc
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import weakref
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl, Qt, QPointF, QRect, QThread
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression
from shiboken6 import isValid
from services.ai_analysis import AIAnalysisService, AnalysisError, build_analysis_snapshot, format_analysis_report
from services.app_context import AppContext
from services.deepseek_client import DeepSeekConfig, DeepSeekError
from services.storage import LocalStorage

APP = QGuiApplication.instance() or QGuiApplication([])
SNAPSHOT = build_analysis_snapshot([{'id': 'I1', 'severity_score': 86, 'severity_level': '高', 'status': 'new'}], [], 500, 60)
ANALYSIS = dict(summary='建议现场复核。', recommended_plan_id=None,
                plan_comparisons=[], inspection_findings=[], missing_information=['裂缝宽度'])
RESULT = dict(analysis=ANALYSIS, model='mock-served-model', usage={'total_tokens': 23}, created_at='2026-10-15 04:00:00')


def spin(predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(.005)
    assert predicate(), 'Qt AI result timed out'


def set_reference_viewport(window, size, seconds=3):
    """Establish a mapped normal viewport before sampling frozen rectangles.

    Xorg can deliver the initial WM maximization after a resize request. Wait
    for that first mapping, then request normal state and one atomic geometry.
    Readiness uses actual viewport and stable polished layout, never expected
    control rectangles, so a stable layout regression still fails below.
    """
    assert QTest.qWaitForWindowExposed(window, int(seconds * 1000)), 'AI reference window was not exposed'
    normal_restore_seen = [window.windowState() == Qt.WindowNoState]

    class NormalRestoreObserver(QObject):
        def eventFilter(self, watched, event):
            if event.type() == QEvent.WindowStateChange and watched.windowState() == Qt.WindowNoState:
                normal_restore_seen[0] = True
            return False

    def wait_for_stable_layout(expected_size=None):
        deadline = time.monotonic() + seconds
        previous = None
        stable_since = None
        while time.monotonic() < deadline:
            window.requestUpdate()
            QTest.qWait(10)
            items = window.findChildren(QQuickItem)
            for item in items:
                item.ensurePolished()
            geometry = (window.width(), window.height())
            layout = (geometry, tuple((item.x(), item.y(), item.width(), item.height())
                                      for item in items if item.isVisible()))
            ready = (normal_restore_seen[0] and window.isExposed()
                     and window.windowState() == Qt.WindowNoState
                     and (expected_size is None or geometry == expected_size))
            if ready and layout == previous:
                if stable_since is None:
                    stable_since = time.monotonic()
                elif time.monotonic() - stable_since >= .05:
                    return
            else:
                stable_since = None
            previous = layout if ready else None
        raise AssertionError(f'AI reference viewport did not settle: requested={expected_size}, '
                             f'actual={(window.width(), window.height())}, '
                             f'state={window.windowState()}, exposed={window.isExposed()}, '
                             f'normal_restore_seen={normal_restore_seen[0]}')

    observer = NormalRestoreObserver()
    window.installEventFilter(observer)
    try:
        window.showNormal()
        # The local state getter changes before Xorg restores the native size.
        # Await that event and settled geometry before the single target resize.
        wait_for_stable_layout()
    finally:
        window.removeEventFilter(observer)
        observer.deleteLater()
    window.setGeometry(QRect(window.x(), window.y(), *size))
    wait_for_stable_layout(size)


class AITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.storage = LocalStorage(self.path/'test.db')
        self.addCleanup(self.storage.close)
        # No tests read environment credentials or perform real HTTP.
        self.addCleanup(patch.stopall)
        patch('services.deepseek_client.urlopen', side_effect=AssertionError('Real HTTP forbidden')).start()
        patch.object(DeepSeekConfig, 'from_environment', side_effect=AssertionError('Real credentials forbidden')).start()
        self.complete = patch('services.ai_analysis.DeepSeekClient.complete', return_value={
            'content': json.dumps(ANALYSIS), 'model': RESULT['model'], 'usage': RESULT['usage']}).start()
        self.service = AIAnalysisService(DeepSeekConfig(api_key='synthetic-session-key', timeout=2, max_tokens=128))
        self.context = AppContext(self.storage, None, None, self.service)
        self.current = deepcopy(SNAPSHOT)
        self.controllers = []
        self.gates = []
        self.addCleanup(self.close_controllers)

    def close_controllers(self):
        self.assertEqual(QThread.currentThread(), APP.thread())
        gates, self.gates = self.gates, []
        controllers, self.controllers = self.controllers, []
        runners = [controller._runner for controller in controllers]
        for gate in gates:
            gate.set()
        for controller in controllers:
            if isValid(controller):
                controller.close(wait=True)
        for controller in controllers:
            if isValid(controller):
                controller.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        APP.processEvents()
        for controller, runner in zip(controllers, runners):
            self.assertFalse(isValid(controller))
            self.assertFalse(isValid(runner))

    def controller(self, name='AIAnalysisController', **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.controllers.ai'), 'T9 AI controllers are missing')
        from ui_qt.controllers import ai
        if name == 'AIAnalysisController':
            kwargs.setdefault('snapshot_provider', lambda: self.current)
        result = getattr(ai, name)(self.context, **kwargs)
        self.controllers.append(result)
        return result

    def settings(self):
        return self.controller('AISettingsController')

    def block_generation(self):
        gate = threading.Event()
        started = threading.Event()
        self.gates.append(gate)
        original = self.service.analyze
        calls = []
        def analyze(snapshot, *, config=None):
            calls.append((deepcopy(snapshot), config))
            started.set()
            gate.wait(3)
            return original(snapshot, config=config)
        self.service.analyze = analyze
        return started, gate, calls

    def test_cleanup_destroys_native_objects_on_ui_before_worker_gc(self):
        controller = self.controller()
        runner = controller._runner
        ui_thread = threading.get_ident()
        destroyed = []
        controller.destroyed.connect(lambda: destroyed.append(
            ('controller', threading.get_ident(), QThread.currentThread() == APP.thread())), Qt.DirectConnection)
        runner.destroyed.connect(lambda: destroyed.append(
            ('runner', threading.get_ident(), QThread.currentThread() == APP.thread())), Qt.DirectConnection)
        started, gate, _ = self.block_generation()
        controller.generate()
        self.assertTrue(started.wait(1))
        self.close_controllers()
        # These checks precede worker GC: losing a signal callback cannot make
        # the test pass while leaving an actual Qt object alive on that worker.
        self.assertFalse(isValid(controller))
        self.assertFalse(isValid(runner))
        self.assertEqual(self.controllers, [])
        self.assertEqual(destroyed, [('controller', ui_thread, True), ('runner', ui_thread, True)])
        self.assertFalse(runner._state.pending)
        self.assertTrue(runner._state.closed)
        self.assertEqual(self.storage.list_ai_analyses(), [])
        self.close_controllers()  # Registered cleanup may call it again.

        wrappers = [weakref.ref(controller), weakref.ref(runner)]
        cycle = [controller, runner]
        cycle.append(cycle)
        del controller, runner, cycle

        def collect_on_worker():
            worker_thread = threading.get_ident()
            gc.collect()
            return worker_thread

        with ThreadPoolExecutor(max_workers=1) as executor:
            self.assertNotEqual(executor.submit(collect_on_worker).result(timeout=3), ui_thread)
        APP.processEvents()
        self.assertTrue(all(ref() is None or not isValid(ref()) for ref in wrappers))
        self.assertEqual(destroyed, [('controller', ui_thread, True), ('runner', ui_thread, True)])
        self.assertEqual(self.storage.list_ai_analyses(), [])
        retired = self.settings()
        retired_runner = retired._runner
        retired.deleteLater()  # A QML/native owner may have retired it first.
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.close_controllers()
        self.assertFalse(isValid(retired))
        self.assertFalse(isValid(retired_runner))
        self.assertEqual(self.controllers, [])

    def save_history(self, **changes):
        result = deepcopy(RESULT)
        result.update(changes)
        return self.storage.save_ai_analysis(deepcopy(SNAPSHOT), result)

    def test_settings_apply_persists_model_only_with_session_key_and_notification(self):
        c = self.settings()
        applied = []
        c.settingsApplied.connect(lambda: applied.append(True))
        c.applySettings('  synthetic-new-key  ', ' custom-model ')
        self.assertEqual(self.service.config.api_key, 'synthetic-new-key')
        self.assertEqual(self.service.config.model, 'custom-model')
        self.assertEqual(self.storage.get_setting('deepseek_model'), 'custom-model')
        self.assertEqual(applied, [True])
        self.assertNotIn(b'synthetic-new-key', self.storage.db_path.read_bytes())
        self.assertNotIn('synthetic-new-key', c.statusText)

    def test_invalid_settings_do_not_replace_config_or_persist_model(self):
        c = self.settings()
        original = self.service.config
        for key, model in [('invalid key', 'model'), ('key', '')]:
            c.applySettings(key, model)
            self.assertEqual(self.service.config, original)
            self.assertIn('无效', c.statusText)
        self.assertIsNone(self.storage.get_setting('deepseek_model'))

    def test_settings_model_save_failure_preserves_session_and_reports_it(self):
        c = self.settings()
        with patch.object(self.storage, 'set_setting', side_effect=OSError('private path')):
            c.applySettings('synthetic-other-key', 'other-model')
        self.assertEqual(self.service.config.model, 'other-model')
        self.assertIn('保存失败', c.statusText)
        self.assertNotIn('private', c.statusText)

    def test_connection_tests_unapplied_form_and_preserves_session(self):
        c = self.settings()
        configs = []
        old = self.service.config
        def test(client):
            configs.append(client.config)
            return 'mock-tested-model'
        with patch('services.deepseek_client.DeepSeekClient.test_connection', autospec=True, side_effect=test):
            c.testConnection(' synthetic-form-key ', 'form-model')
            spin(lambda: not c.busy)
        self.assertEqual(configs[0].api_key, 'synthetic-form-key')
        self.assertEqual(configs[0].model, 'form-model')
        self.assertEqual(configs[0].timeout, old.timeout)
        self.assertEqual(self.service.config, old)
        self.assertIsNone(self.storage.get_setting('deepseek_model'))
        self.assertIn('连接成功', c.statusText)

    def test_connection_empty_input_zero_requests_and_busy_blocks_apply(self):
        c = self.settings()
        with patch('services.deepseek_client.DeepSeekClient.test_connection') as test:
            c.testConnection('', 'model')
            c.testConnection('key', '')
            test.assert_not_called()
        gate = threading.Event()
        self.gates.append(gate)
        with patch('services.deepseek_client.DeepSeekClient.test_connection', side_effect=lambda: gate.wait(3) or 'model') as test:
            c.testConnection('synthetic-form-key', 'model')
            c.testConnection('synthetic-form-key', 'model')
            c.applySettings('synthetic-rejected-key', 'changed')
            self.assertEqual(self.service.config.model, 'deepseek-flash')
            gate.set()
            spin(lambda: not c.busy)
            self.assertEqual(test.call_count, 1)

    def test_known_and_unexpected_errors_are_safe_and_retryable(self):
        c = self.controller()
        with patch.object(self.service, 'analyze', side_effect=AnalysisError('模型返回了未知方案，请重试。')):
            c.generate()
            spin(lambda: not c.busy)
        self.assertIn('未知方案', c.statusText)
        with patch.object(self.service, 'analyze', side_effect=RuntimeError('synthetic-session-key private endpoint')):
            c.generate()
            spin(lambda: not c.busy)
        self.assertNotIn('private', c.statusText)
        self.assertNotIn('synthetic-session-key', c.statusText)
        c.generate()
        spin(lambda: not c.busy)
        self.assertIn('已保存', c.statusText)

    def test_connection_error_redacts_form_key_even_from_known_exception(self):
        c = self.settings()
        with patch('services.deepseek_client.DeepSeekClient.test_connection', side_effect=DeepSeekError('失败 synthetic-form-key')):
            c.testConnection('synthetic-form-key', 'model')
            spin(lambda: not c.busy)
        self.assertNotIn('synthetic-form-key', c.statusText)
        self.assertIn('失败', c.statusText)

    def test_empty_snapshot_and_no_key_make_zero_api_calls(self):
        c = self.controller()
        self.current.update(total_records=0, inspections=[])
        c.generate()
        self.assertIn('不会发送', c.statusText)
        self.current = deepcopy(SNAPSHOT)
        self.service.configure('', 'model')
        c.generate()
        self.assertIn('密钥', c.statusText)
        self.complete.assert_not_called()
        self.assertEqual(self.storage.list_ai_analyses(), [])

    def test_generation_freezes_nested_snapshot_and_config_and_saves_only_ai_history(self):
        before = self.storage.list_inspections(), self.storage.list_decisions()
        c = self.controller()
        started, gate, calls = self.block_generation()
        c.generate()
        c.generate()
        self.assertTrue(started.wait(1))
        self.current['inspections'][0]['severity_score'] = 1
        self.current['fingerprint'] = 'changed'
        self.service.configure('synthetic-changed-key', 'changed-model')
        gate.set()
        spin(lambda: not c.busy)
        history = self.storage.list_ai_analyses()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['snapshot'], SNAPSHOT)
        self.assertEqual(calls[0][1].model, 'deepseek-flash')
        self.assertEqual(len(calls), 1)
        self.assertIn('已变化', c.freshnessText)
        self.assertEqual((self.storage.list_inspections(), self.storage.list_decisions()), before)
        self.assertIn('建议现场复核', c.reportText)

    def test_save_failure_keeps_report_for_txt_export(self):
        c = self.controller()
        with patch.object(self.storage, 'save_ai_analysis', side_effect=OSError('private db path')):
            c.generate()
            spin(lambda: not c.busy)
        self.assertIn('未保存', c.statusText)
        self.assertIn('建议现场复核', c.reportText)
        self.assertEqual(self.storage.list_ai_analyses(), [])
        output = self.path/'中文 报告.txt'
        c.exportTxt(QUrl.fromLocalFile(str(output)).toString())
        self.assertEqual(output.read_text(encoding='utf-8'), c.reportText)
        self.assertNotIn('private', c.statusText)

    def test_last_history_loads_without_api_and_export_preserves_format(self):
        record = self.save_history()
        c = self.controller()
        self.assertEqual(c.reportText, format_analysis_report(record))
        self.assertIn('已读取', c.statusText)
        self.assertIn('一致', c.freshnessText)
        self.complete.assert_not_called()
        c.exportTxt(str(self.path/'saved.txt'))
        self.assertEqual((self.path/'saved.txt').read_text(), c.reportText)
        self.assertIn('已导出', c.statusText)

    def test_corrupt_history_and_read_error_keep_existing_report(self):
        self.save_history()
        c = self.controller()
        text = c.reportText
        with patch.object(self.storage, 'list_ai_analyses', return_value=[{'snapshot': {}}]):
            c.loadLast()
        self.assertEqual(c.reportText, text)
        self.assertIn('格式化失败', c.statusText)
        with patch.object(self.storage, 'list_ai_analyses', side_effect=OSError('private')):
            c.loadLast()
        self.assertEqual(c.reportText, text)
        self.assertIn('读取历史分析失败', c.statusText)

    def test_freshness_rechecks_current_data_and_failure_is_explicit(self):
        self.save_history()
        c = self.controller()
        self.current['fingerprint'] = 'changed'
        c.refreshFreshness()
        self.assertIn('已变化', c.freshnessText)
        c.snapshot_provider = lambda: (_ for _ in ()).throw(OSError('private'))
        c.refreshFreshness()
        self.assertIn('无法核对', c.freshnessText)
        c.generate()
        self.assertIn('无法读取', c.statusText)
        self.complete.assert_not_called()

    def test_export_empty_cancel_remote_and_write_failure_do_not_erase_report(self):
        c = self.controller()
        c.exportTxt(str(self.path/'empty.txt'))
        self.assertFalse((self.path/'empty.txt').exists())
        self.save_history()
        c.loadLast()
        text = c.reportText
        old_status = c.statusText
        c.exportTxt('')
        self.assertEqual(c.statusText, old_status)
        c.exportTxt('https://example.invalid/report.txt')
        self.assertIn('本地', c.statusText)
        c.exportTxt(str(self.path/'missing'/'report.txt'))
        self.assertIn('导出失败', c.statusText)
        self.assertEqual(c.reportText, text)

    def test_cancel_generation_suppresses_late_save_and_allows_retry(self):
        c = self.controller()
        started, gate, calls = self.block_generation()
        c.generate()
        self.assertTrue(started.wait(1))
        c.cancel()
        self.assertFalse(c.busy)
        gate.set()
        spin(lambda: not c._runner._state.pending)
        APP.processEvents()
        self.assertEqual(self.storage.list_ai_analyses(), [])
        self.assertFalse(c.reportText)
        c.generate()
        spin(lambda: not c.busy)
        self.assertEqual(len(self.storage.list_ai_analyses()), 1)

    def test_close_generation_cannot_write_or_touch_reopened_controller(self):
        c = self.controller()
        started, gate, calls = self.block_generation()
        c.generate()
        self.assertTrue(started.wait(1))
        c.close()
        reopened = self.controller()
        gate.set()
        c.close(wait=True)
        APP.processEvents()
        self.assertFalse(c.busy)
        self.assertFalse(reopened.reportText)
        self.assertEqual(self.storage.list_ai_analyses(), [])
        c.generate()
        c.loadLast()
        self.assertEqual(len(calls), 1)

    def test_settings_cancel_and_close_suppress_late_connection_results(self):
        c = self.settings()
        gate = threading.Event()
        started = threading.Event()
        self.gates.append(gate)
        def test():
            started.set()
            gate.wait(3)
            return 'late-model'
        with patch('services.deepseek_client.DeepSeekClient.test_connection', side_effect=test):
            c.testConnection('synthetic-form-key', 'model')
            self.assertTrue(started.wait(1))
            c.cancel()
            status = c.statusText
            gate.set()
            spin(lambda: not c._runner._state.pending)
            APP.processEvents()
        self.assertEqual(c.statusText, status)
        c.close()
        c.applySettings('synthetic-key', 'cannot-apply')
        self.assertEqual(self.service.config.model, 'deepseek-flash')
        self.assertEqual(c.apiKey, '')

    def test_default_provider_reuses_legacy_summary_and_omits_paths(self):
        self.storage.save_inspection(dict(id='real-temp-row', scene_type='道路', severity_score=90, severity_level='高', source_path='/private/image.jpg'))
        c = self.controller(snapshot_provider=None)
        c.generate()
        spin(lambda: not c.busy)
        snapshot = self.storage.list_ai_analyses()[0]['snapshot']
        self.assertEqual(snapshot['total_records'], 1)
        self.assertEqual(snapshot['inspections'][0]['id'], 'real-temp-row')
        self.assertNotIn('/private/image.jpg', json.dumps(snapshot))
        self.assertTrue(snapshot['plans'])

    def test_qml_form_actions_keep_unapplied_draft_and_use_current_values(self):
        c = self.settings()
        engine = QQmlEngine()
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('ui_qt/qml/AISettingsWindow.qml').resolve())))
        window = component.createWithInitialProperties({'controller': c})
        self.assertIsNotNone(window)
        try:
            field = window.findChild(QQuickItem, 'apiKeyInput')
            model = window.findChild(QQuickItem, 'modelInput')
            test_button = window.findChild(QQuickItem, 'testAIConnection')
            apply_button = window.findChild(QQuickItem, 'applyAISettings')
            field.setProperty('text', 'synthetic-form-key')
            model.setProperty('editText', 'custom-form-model')
            QTest.qWait(10)
            def click(item):
                point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
            with patch('services.deepseek_client.DeepSeekClient.test_connection', return_value='mock-tested-model'):
                click(test_button)
                spin(lambda: not c.busy)
            self.assertIn('连接成功', c.statusText)
            self.assertEqual(field.property('text'), 'synthetic-form-key')
            self.assertEqual(model.property('editText'), 'custom-form-model')
            self.assertEqual(self.service.config.model, 'deepseek-flash')
            click(apply_button)
            self.assertEqual(self.service.config.model, 'custom-form-model')
            self.assertEqual(self.service.config.api_key, 'synthetic-form-key')
            self.assertEqual(self.storage.get_setting('deepseek_model'), 'custom-form-model')
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_qml_report_actions_refresh_history_and_request_settings(self):
        c = self.controller()
        engine = QQmlEngine()
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('ui_qt/qml/AIAnalysisWindow.qml').resolve())))
        window = component.createWithInitialProperties({'controller': c})
        self.assertIsNotNone(window)
        calls = []
        c.settingsRequested.connect(lambda: calls.append('settings'))
        try:
            QTest.qWait(10)
            def click(name):
                item = window.findChild(QQuickItem, name)
                point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
            click('analysisSettings')
            self.assertEqual(calls, ['settings'])
            click('generateAnalysis')
            spin(lambda: not c.busy)
            self.assertIn('建议现场复核', c.reportText)
            self.save_history(analysis=dict(ANALYSIS, summary='最新历史报告'))
            click('loadLastAnalysis')
            self.assertIn('最新历史报告', c.reportText)
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_qml_frozen_legacy_control_geometry_at_default_and_minimum_sizes(self):
        # Final Tk 8.6 / Noto Sans CJK SC widget geometries captured at T0.
        # Assert complete control rectangles, not just nominal padding values.
        cases = [
            ('AISettingsWindow.qml', 'AISettingsController', (947, 651), {
                'apiKeyInput': (43, 163, 861, 53), 'modelInput': (43, 271, 861, 49),
                'applyAISettings': (43, 334, 128, 56), 'testAIConnection': (181, 334, 128, 56),
                'aiSettingsStatus': (43, 406, 861, 36)}),
            ('AIAnalysisWindow.qml', 'AIAnalysisController', (1180, 812), {
                'generateAnalysis': (22, 121, 130, 46), 'loadLastAnalysis': (161, 121, 142, 46),
                'analysisSettings': (312, 121, 162, 46), 'exportAnalysis': (483, 121, 106, 46),
                'analysisReportFrame': (22, 181, 1136, 513), 'analysisCounts': (22, 704, 1136, 28),
                'analysisStatus': (22, 734, 1136, 28), 'analysisFreshness': (22, 762, 1136, 28)}),
            ('AIAnalysisWindow.qml', 'AIAnalysisController', (760, 560), {
                'generateAnalysis': (22, 115, 121, 44), 'loadLastAnalysis': (152, 115, 130, 44),
                'analysisSettings': (291, 115, 150, 44), 'exportAnalysis': (450, 115, 99, 44),
                'analysisReportFrame': (22, 173, 716, 275), 'analysisCounts': (22, 458, 716, 26),
                'analysisStatus': (22, 486, 716, 26), 'analysisFreshness': (22, 512, 716, 26)}),
        ]
        self.save_history()
        for filename, cls, size, expected in cases:
            with self.subTest(filename=filename, size=size):
                c = self.controller(cls)
                engine = QQmlEngine()
                warnings = []
                engine.warnings.connect(lambda values: warnings.extend(e.toString() for e in values))
                component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('ui_qt/qml', filename).resolve())))
                window = component.createWithInitialProperties({'controller': c})
                self.assertIsNotNone(window)
                try:
                    if cls == 'AISettingsController':
                        # Forced reference viewport only; user resizing remains disabled.
                        window.setProperty('fixedWindowWidth', size[0])
                        window.setProperty('fixedWindowHeight', size[1])
                    set_reference_viewport(window, size)
                    for name, rectangle in expected.items():
                        item = window.findChild(QQuickItem, name)
                        self.assertIsNotNone(item, name)
                        point = item.mapToScene(QPointF(0, 0))
                        observed = (point.x(), point.y(), item.width(), item.height())
                        for actual, wanted in zip(observed, rectangle):
                            self.assertLessEqual(abs(actual - wanted), 2, f'{name}: {observed} != {rectangle}')
                    self.assertEqual(warnings, [])
                finally:
                    window.close()
                    window.deleteLater()
                    engine.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_qml_model_editor_preserves_legacy_text_origin_and_visible_border(self):
        c = self.settings()
        engine = QQmlEngine()
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('ui_qt/qml/AISettingsWindow.qml').resolve())))
        window = component.createWithInitialProperties({'controller': c})
        self.assertIsNotNone(window)
        try:
            window.setProperty('fixedWindowWidth', 947)
            window.setProperty('fixedWindowHeight', 651)
            window.setWidth(947)
            window.setHeight(651)
            QTest.qWait(30)
            model = window.findChild(QQuickItem, 'modelInput')
            editor = model.property('contentItem')
            origin = editor.mapToScene(QPointF(editor.property('leftPadding'), 0))
            # Captured Tk Combobox text starts at x=45: 43px frame + 2px inset.
            with self.subTest(contract='text origin'):
                self.assertLessEqual(abs(origin.x() - 45), 2)
            shot = window.grabWindow()
            self.assertFalse(shot.isNull())
            for y in (271, 319):
                with self.subTest(contract='visible border', y=y):
                    self.assertEqual(shot.pixelColor(200, y).name(), '#9a9a9a')
            # Dark glyph bounds in the frozen Tk capture, excluding its frame.
            # This also catches vertical drift hidden by outer-frame assertions.
            glyph_rows = [y for y in range(272, 318) for x in range(44, 350)
                          if max(shot.pixelColor(x, y).getRgb()[:3]) < 100]
            self.assertTrue(glyph_rows)
            with self.subTest(contract='text vertical bounds'):
                self.assertLessEqual(abs(min(glyph_rows) - 282), 2)
                self.assertLessEqual(abs(max(glyph_rows) - 307), 2)
            # Exercise real keyboard editing, not only ComboBox.editText writes.
            editor.forceActiveFocus()
            QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
            for character in 'custom-editor-model':
                QTest.keyClick(window, character)
            self.assertEqual(model.property('editText'), 'custom-editor-model')
            apply = window.findChild(QQuickItem, 'applyAISettings')
            point = apply.mapToScene(QPointF(apply.width()/2, apply.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, pos=point)
            self.assertEqual(self.service.config.model, 'custom-editor-model')
        finally:
            window.close()
            window.deleteLater()
            engine.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_qml_settings_mask_editable_models_and_analysis_plain_text_layout(self):
        qml = Path('ui_qt/qml')
        for filename, name in [('AISettingsWindow.qml', 'AISettingsController'), ('AIAnalysisWindow.qml', 'AIAnalysisController')]:
            with self.subTest(filename=filename):
                self.assertTrue((qml/filename).exists(), filename+' missing')
                c = self.controller(name)
                engine = QQmlEngine()
                warnings = []
                engine.warnings.connect(lambda messages: warnings.extend(e.toString() for e in messages))
                component = QQmlComponent(engine, QUrl.fromLocalFile(str((qml/filename).resolve())))
                window = component.createWithInitialProperties({'controller': c})
                self.assertIsNotNone(window, '\n'.join(e.toString() for e in component.errors()))
                try:
                    APP.processEvents()
                    if name == 'AISettingsController':
                        self.assertEqual(window.minimumWidth(), window.maximumWidth())
                        self.assertEqual(window.minimumHeight(), window.maximumHeight())
                        self.assertEqual(window.minimumWidth(), window.width())
                        field = window.findChild(QObject, 'apiKeyInput')
                        self.assertIsNotNone(field)
                        self.assertEqual(QQmlExpression(engine.rootContext(), field, 'echoMode').evaluate()[0], 2)
                        self.assertNotIn('synthetic', field.property('displayText'))
                        self.assertTrue(window.findChild(QObject, 'modelInput').property('editable'))
                        self.assertEqual(window.findChild(QObject, 'modelInput').property('leftPadding'), 2)
                        self.assertEqual(window.findChild(QObject, 'apiKeyBackground').property('color').name(), '#f7fbff')
                    else:
                        report = window.findChild(QObject, 'analysisReport')
                        self.assertIsNotNone(report)
                        self.assertTrue(report.property('readOnly'))
                        self.assertEqual(QQmlExpression(engine.rootContext(), report, 'textFormat').evaluate()[0], 0)
                        scrollbar = window.findChild(QObject, 'analysisReportScrollbar')
                        self.assertIsNotNone(scrollbar)
                        self.assertEqual(QQmlExpression(engine.rootContext(), scrollbar, 'policy').evaluate()[0], 2)
                        self.assertTrue(scrollbar.property('visible'))
                        for button in ('generateAnalysis', 'loadLastAnalysis', 'analysisSettings', 'exportAnalysis'):
                            self.assertIsNotNone(window.findChild(QObject, button))
                        window.setWidth(760)
                        window.setHeight(560)
                    window.setProperty('manualZoom', 2)
                    APP.processEvents()
                    scroll = window.findChild(QObject, 'pageScroll')
                    self.assertIsNotNone(scroll)
                    self.assertGreater(scroll.property('contentHeight'), 0)
                    self.assertEqual(scroll.property('padding'), 22)
                    button_name = 'applyAISettings' if name == 'AISettingsController' else 'generateAnalysis'
                    button = window.findChild(QObject, button_name)
                    self.assertEqual(button.property('leftPadding'), 12)
                    self.assertEqual(button.property('topPadding'), 7)
                    self.assertEqual(warnings, [])
                    window.close()
                    self.assertTrue(c._closed)
                finally:
                    window.close()
                    window.deleteLater()
                    engine.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
