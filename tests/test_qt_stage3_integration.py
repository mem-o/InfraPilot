"""T9 navigation and persistent disposable-preview boundary tests."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtGui import QGuiApplication
APP=QGuiApplication.instance() or QGuiApplication([])

class PersistentPreviewTests(unittest.TestCase):
    def test_persistent_preview_reopens_only_owned_test_database_without_migration(self):
        import inspect
        from main_qt import preview_context
        self.assertIn('directory', inspect.signature(preview_context).parameters,
                      'A separately marked preview directory must support restart without production DB input')
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'disposable-preview'
            with preview_context(demo=True, directory=path) as context:
                self.assertEqual(context.ai_service.config.api_key, '')
                context.storage.set_setting('deepseek_model', 'saved-test-model')
                from services.infra.repository import InfraRepository
                from services.infra.contracts import QuerySpec
                self.assertEqual(InfraRepository(context.storage.db_path).query(QuerySpec(entity='assets')).total_count, 9)
            self.assertTrue((path / 'preview.db').is_file())
            with patch('main_qt.InfraRepository.migrate', side_effect=AssertionError('reopen must not migrate')):
                with preview_context(directory=path) as context:
                    self.assertEqual(context.ai_service.config.api_key, '')
                    self.assertEqual(context.ai_service.config.model, 'saved-test-model')
                    self.assertEqual(InfraRepository(context.storage.db_path).query(QuerySpec(entity='assets')).total_count, 9)

    def test_explicit_local_knowledge_model_root_reaches_workspace_runtime(self):
        from main_qt import main
        with tempfile.TemporaryDirectory() as root:
            model_root=Path(root)/'existing-local-models';model_root.mkdir()
            with patch('main_qt.run_qt',return_value=0) as run:
                try:result=main(['--knowledge-model-root',str(model_root)])
                except SystemExit as exc:self.fail(f'Local knowledge model option is missing: {exc}')
            self.assertEqual(result,0)
            self.assertEqual(run.call_args.kwargs['model_root'],model_root)

    def test_unmarked_existing_directory_is_rejected_byte_for_byte(self):
        import inspect
        from main_qt import preview_context
        self.assertIn('directory', inspect.signature(preview_context).parameters)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'business';path.mkdir();db=path/'preview.db';db.write_bytes(b'not an owned preview')
            before={p.name:p.read_bytes() for p in path.iterdir()}
            with self.assertRaises(ValueError):
                with preview_context(directory=path): self.fail('unmarked directory opened')
            self.assertEqual({p.name:p.read_bytes() for p in path.iterdir()},before)

    def test_persistent_reopen_rejects_symlinked_database_before_open(self):
        import inspect
        from main_qt import preview_context
        self.assertIn('directory', inspect.signature(preview_context).parameters)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'test-preview'
            with preview_context(directory=path): pass
            real=Path(root)/'elsewhere.db';(path/'preview.db').rename(real)
            (path/'preview.db').symlink_to(real)
            before=real.read_bytes()
            with self.assertRaises(ValueError):
                with preview_context(directory=path): self.fail('linked database opened')
            self.assertEqual(real.read_bytes(),before)

    def test_default_preview_stays_disposable_and_does_not_read_environment_key(self):
        from main_qt import preview_context
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY':'must-not-read'}):
            with preview_context() as context:
                path=context.storage.db_path
                self.assertEqual(context.ai_service.config.api_key,'')
                self.assertTrue(path.is_file())
        self.assertFalse(path.exists())

class AIRoutingTests(unittest.TestCase):
    def test_existing_admin_and_decision_actions_emit_navigation_requests(self):
        from PySide6.QtGui import QGuiApplication
        from main_qt import preview_context
        from ui_qt.controllers.admin import AdminController
        from ui_qt.controllers.decision import DecisionController
        from ui_qt.image_provider import FigureImageProvider
        app=QGuiApplication.instance() or QGuiApplication([])
        with preview_context() as context:
            images=FigureImageProvider()
            for cls, signal, slot in ((AdminController,'settingsRequested','openSettings'),
                                      (DecisionController,'analysisRequested','openAnalysis')):
                controller=cls(context,images)
                try:
                    self.assertTrue(hasattr(controller,signal),f'{cls.__name__} needs real T9 navigation')
                    emitted=[];getattr(controller,signal).connect(lambda:emitted.append(True))
                    getattr(controller,slot)();self.assertEqual(emitted,[True])
                    controller.close();getattr(controller,slot)();self.assertEqual(emitted,[True])
                finally:controller.close(wait=True)

    def test_role_runtime_opens_real_owned_ai_windows_and_reuses_live_generation(self):
        from shiboken6 import isValid
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QCoreApplication,QEvent
        from main_qt import preview_context
        from ui_qt.app import create_roles_runtime
        app=QGuiApplication.instance() or QGuiApplication([])
        with preview_context() as context:
            runtime=create_roles_runtime(context)
            try:
                admin=runtime.open_window('admin')
                runtime.controllers['admin'].openSettings();app.processEvents()
                self.assertTrue(any(w.objectName()=='aiSettingsWindow' for w in runtime.windows.values()),
                                'Administrator action must open a real owned QML AI settings window')
                settings=runtime.open_window('ai-settings',admin)
                self.assertIs(settings,runtime.open_window('ai-settings',admin))
                decision=runtime.open_window('decision')
                runtime.controllers['decision'].openAnalysis();app.processEvents()
                analysis=runtime.windows.get('ai-analysis')
                self.assertIsNotNone(analysis)
                other=runtime.open_window('ai-settings',analysis)
                self.assertIsNot(settings,other,'Original parent-owned settings dialogs must not steal each other')
                admin.close();app.processEvents()
                self.assertTrue(not isValid(settings) or not settings.isVisible())
                self.assertTrue(other.isVisible())
                decision.close();app.processEvents()
                self.assertFalse(analysis.isVisible());self.assertTrue(not isValid(other) or not other.isVisible())
            finally:
                runtime.close(wait=True);runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_closed_owner_generations_release_ai_settings_windows_and_controllers(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from main_qt import preview_context
        from ui_qt.app import create_roles_runtime
        from shiboken6 import isValid
        for root_kind in ('admin', 'decision'):
            with self.subTest(root_kind=root_kind), preview_context() as context:
                runtime = create_roles_runtime(context)
                retired = []
                try:
                    for cycle in range(8):
                        owner = runtime.open_window(root_kind)
                        if root_kind == 'decision':
                            parent = runtime.open_window('ai-analysis', owner)
                        else:
                            parent = owner
                        window = runtime.open_window('ai-settings', parent)
                        controller = window.property('controller')
                        self.assertIs(window, runtime.open_window('ai-settings', parent))
                        retired.append((window, controller))
                        owner.close()
                        APP.processEvents()
                        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                        self.assertFalse(isValid(window), f'{root_kind} cycle {cycle}: closed settings window retained')
                        self.assertFalse(isValid(controller), f'{root_kind} cycle {cycle}: closed settings controller retained')
                        self.assertFalse(any(isinstance(key, tuple) and key[0] == 'ai-settings' for key in runtime.windows))
                        self.assertFalse(any(isinstance(key, tuple) and key[0] == 'ai-settings' for key in runtime.controllers))
                    self.assertTrue(all(not isValid(w) and not isValid(c) for w, c in retired))
                finally:
                    runtime.close(wait=True)
                    runtime.engine.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_owned_settings_close_during_connection_releases_qobjects_and_isolates_reopen(self):
        import threading
        import time
        from PySide6.QtCore import QCoreApplication, QEvent
        from main_qt import preview_context
        from ui_qt.app import create_roles_runtime
        from shiboken6 import isValid
        from PySide6.QtTest import QTest
        started, release = threading.Event(), threading.Event()
        def connection():
            started.set()
            release.wait(8)
            return 'late-old-model'
        with preview_context() as context, patch('services.deepseek_client.DeepSeekClient.test_connection', side_effect=connection):
            runtime = create_roles_runtime(context)
            try:
                owner = runtime.open_window('admin')
                window = runtime.open_window('ai-settings', owner)
                controller = window.property('controller')
                state = controller._runner._state
                controller.testConnection('synthetic-key', 'test-model')
                self.assertTrue(started.wait(1))
                before = time.monotonic()
                owner.close()
                self.assertLess(time.monotonic() - before, .5, 'Closing must not join an in-flight request')
                APP.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.assertFalse(isValid(window))
                self.assertFalse(isValid(controller))
                self.assertIn(state, runtime._pending_workers)
                reopened_owner = runtime.open_window('admin')
                reopened = runtime.open_window('ai-settings', reopened_owner)
                fresh = reopened.property('controller')
                status = fresh.statusText
                release.set()
                deadline = time.monotonic() + 3
                while state.pending and time.monotonic() < deadline:
                    QTest.qWait(10)
                APP.processEvents()
                self.assertFalse(state.pending)
                self.assertEqual(fresh.statusText, status)
                self.assertFalse(fresh.busy)
                self.assertEqual(context.ai_service.config.api_key, '')
                self.assertEqual(context.storage.list_ai_analyses(), [])
            finally:
                release.set()
                runtime.close(wait=True)
                runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_workspace_final_close_releases_owned_settings_qml_window(self):
        from PySide6.QtCore import QCoreApplication,QEvent
        from main_qt import preview_context
        from ui_qt.app import create_runtime
        import shiboken6
        with preview_context() as context:
            runtime=create_runtime(context);window=runtime.open_settings()
            try:
                runtime.close(wait=True)
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
                self.assertFalse(shiboken6.isValid(window),'Owned CppOwnership settings window must be deleted before Python shutdown')
            finally:
                if shiboken6.isValid(window):window.deleteLater()
                runtime.engine.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_standalone_workspace_settings_apply_session_model_and_close_with_owner(self):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QCoreApplication,QEvent
        from main_qt import preview_context
        from ui_qt.app import create_runtime
        app=QGuiApplication.instance() or QGuiApplication([])
        with preview_context() as context:
            runtime=create_runtime(context)
            try:
                runtime.controller.openSettings();app.processEvents()
                self.assertIsNotNone(getattr(runtime,'settings_window',None),'Workspace must expose current-session AI settings')
                window=runtime.settings_window
                self.assertIs(window,runtime.open_settings())
                runtime.settings_controller.applySettings('synthetic-session-only','synthetic-model')
                model=runtime.controller._current_model()
                self.assertEqual(model.client.config.model,'synthetic-model')
                self.assertEqual(model.client.config.api_key,'synthetic-session-only')
                self.assertNotIn('synthetic-session-only',context.storage.db_path.read_bytes().decode('utf-8',errors='ignore'))
                runtime.engine.rootObjects()[0].close();app.processEvents()
                self.assertFalse(window.isVisible())
            finally:
                runtime.close(wait=True);runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)

if __name__=='__main__':unittest.main()
