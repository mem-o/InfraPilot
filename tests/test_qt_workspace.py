"""Read-only workspace contract; all business writes are temporary setup only."""
import importlib.util
import os
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtGui import QGuiApplication
from services.app_context import AppContext
from services.storage import LocalStorage
from services.infra.repository import InfraRepository
from services.infra.imports import generate_demo

APP = QGuiApplication.instance() or QGuiApplication([])


def spin_until(predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(.005)
    assert predicate(), 'Qt condition did not arrive'


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = LocalStorage(Path(self.temp.name) / 'business.db')
        self.repo = InfraRepository(self.storage.db_path)
        self.repo.migrate()
        batch = generate_demo(20261015, 9)
        self.repo.apply_import(batch, operation_id='test:seed', expected_hash=self.repo.snapshot_hash())
        self.context = AppContext(self.storage, None, None)
        self.controllers = []

    def tearDown(self):
        for controller in self.controllers:
            controller.close(wait=True)
        self.storage.close()
        self.temp.cleanup()

    def controller(self, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.controllers.workspace'),
                             'T6 workspace controller has not been implemented')
        from ui_qt.controllers.workspace import WorkspaceController
        result = WorkspaceController(self.context, **kwargs)
        self.controllers.append(result)
        return result

    def test_query_uses_one_snapshot_for_preview_totals_and_provenance(self):
        controller = self.controller(preview_limit=2)
        before = self.repo.snapshot_hash()
        controller.refresh('all')
        spin_until(lambda: not controller.busy)
        self.assertEqual(controller.totalCount, 9)
        self.assertEqual(controller.returnedCount, 2)
        self.assertEqual(controller.sourceCounts, {'simulated': 9})
        self.assertEqual(controller.assets.rowCount(), 2)
        self.assertEqual(controller.snapshotId, controller.snapshot['id'])
        self.assertEqual(controller.snapshotHash, controller.snapshot['content_hash'])
        self.assertIs(controller.context, self.context)
        self.assertEqual(self.repo.snapshot_hash(), before)

    def test_filter_changes_rows_and_counts_together(self):
        controller = self.controller()
        controller.refresh('bridge')
        spin_until(lambda: not controller.busy)
        self.assertEqual(controller.totalCount, 3)
        self.assertEqual(controller.sourceCounts, {'simulated': 3})
        self.assertEqual(controller.snapshot['filters'], {'asset_type': 'bridge'})
        self.assertTrue(all(row['asset_type'] == 'bridge' for row in controller.snapshot['rows']))
        copy = controller.snapshot
        copy['rows'].clear()
        self.assertEqual(controller.assets.rowCount(), 3)

    def test_invalid_filter_is_rejected_without_writes(self):
        controller = self.controller()
        before = self.repo.snapshot_hash()
        controller.refresh('untrusted SQL')
        self.assertFalse(controller.busy)
        self.assertTrue(controller.errorText)
        self.assertEqual(controller.totalCount, 0)
        self.assertEqual(self.repo.snapshot_hash(), before)

    def test_missing_schema_is_honest_error_without_automatic_migration(self):
        other = LocalStorage(Path(self.temp.name) / 'legacy.db')
        try:
            self.controller()  # First verify implementation exists with a useful RED assertion.
            from ui_qt.controllers.workspace import WorkspaceController
            controller = WorkspaceController(AppContext(other, None, None))
            self.controllers.append(controller)
            controller.refresh('all')
            spin_until(lambda: not controller.busy)
            self.assertIn('未准备', controller.errorText)
            self.assertEqual(controller.totalCount, 0)
            import sqlite3
            with sqlite3.connect(other.db_path) as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE name='infra_assets'").fetchone()[0], 0)
        finally:
            other.close()

    def test_close_prevents_new_queries(self):
        controller = self.controller()
        controller.close()
        controller.refresh('all')
        APP.processEvents()
        self.assertFalse(controller.busy)
        self.assertEqual(controller.totalCount, 0)


if __name__ == '__main__':
    unittest.main()
