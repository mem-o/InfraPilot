"""QML startup is independently testable and never imports Tk."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QGuiApplication
from services.app_context import AppContext
from services.infra.repository import InfraRepository
from services.storage import LocalStorage

APP = QGuiApplication.instance() or QGuiApplication([])


class RuntimeTests(unittest.TestCase):
    def test_qml_engine_loads_real_window_and_closes_controller(self):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.app'), 'T6 Qt runtime is not implemented')
        from ui_qt.app import create_runtime
        with tempfile.TemporaryDirectory() as tmp:
            storage = LocalStorage(Path(tmp) / 'empty.db')
            repo = InfraRepository(storage.db_path)
            repo.migrate()
            context = AppContext(storage, None, None)
            runtime = create_runtime(context, data_mode='测试临时空库')
            try:
                self.assertEqual(len(runtime.engine.rootObjects()), 1)
                root = runtime.engine.rootObjects()[0]
                self.assertEqual(root.objectName(), 'infrapilotWorkspace')
                self.assertGreaterEqual(root.width(), 960)
                root.close()
                APP.processEvents()
                runtime.controller.refresh('all')
                self.assertFalse(runtime.controller.busy)
            finally:
                runtime.close(wait=True)
                runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                storage.close()

    def test_ctrl_q_shortcut_closes_the_qml_window(self):
        from ui_qt.app import create_runtime
        with tempfile.TemporaryDirectory() as tmp:
            storage = LocalStorage(Path(tmp) / 'empty.db')
            InfraRepository(storage.db_path).migrate()
            runtime = create_runtime(AppContext(storage, None, None))
            root = runtime.engine.rootObjects()[0]
            try:
                root.requestActivate()
                QTest.qWait(30)
                QTest.keyClick(root, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
                APP.processEvents()
                self.assertFalse(root.isVisible(), 'Ctrl+Q must close the preview safely')
            finally:
                root.close()
                runtime.close(wait=True)
                runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                storage.close()

    def test_qt_entrypoint_does_not_import_tk_or_widgets(self):
        self.assertTrue(Path('main_qt.py').exists(), 'Independent Qt entrypoint is not implemented')
        result = subprocess.run([sys.executable, '-c',
            "import main_qt, sys, json; print(json.dumps({'tk': 'tkinter' in sys.modules, 'widgets': 'PySide6.QtWidgets' in sys.modules, 'legacy': 'main' in sys.modules}))"],
            capture_output=True, text=True, timeout=30, check=True)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1]), {'tk': False, 'widgets': False, 'legacy': False})

    def test_preview_context_default_is_temporary_empty_and_demo_explicit(self):
        self.assertTrue(Path('main_qt.py').exists(), 'Independent Qt entrypoint is not implemented')
        from main_qt import preview_context
        from services.infra.contracts import QuerySpec
        for demo, expected in ((False, 0), (True, 9)):
            with preview_context(demo=demo) as context:
                path = context.storage.db_path
                snapshot = InfraRepository(path).query(QuerySpec('assets'))
                self.assertEqual(snapshot.total_count, expected)
                self.assertEqual(snapshot.source_counts, {'simulated': 9} if demo else {})
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
