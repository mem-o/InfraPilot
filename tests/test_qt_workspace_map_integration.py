"""T15 shared frozen asset scope and read-only navigation integration."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QGuiApplication
from services.app_context import AppContext
from services.infra.imports import generate_demo
from services.infra.repository import InfraRepository
from services.storage import LocalStorage
APP = QGuiApplication.instance() or QGuiApplication([])


def spin(predicate, seconds=10):
    end = time.monotonic() + seconds
    while not predicate() and time.monotonic() < end:
        APP.processEvents(); time.sleep(.005)
    assert predicate(), 'Workspace integration condition did not arrive'


class WorkspaceMapIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.storage = LocalStorage(self.path/'business.db')
        self.repo = InfraRepository(self.storage.db_path); self.repo.migrate()
        batch = generate_demo(7004, 9)
        for n, row in enumerate(batch.entities['assets'][:-1]):
            row.update(crs='EPSG:4326', geometry_json={'type':'Point','coordinates':[116.3+n*.01,39.9]})
        batch = replace(batch, content_hash=batch.computed_hash())
        self.repo.apply_import(batch, operation_id='synthetic:seed', expected_hash=self.repo.snapshot_hash())
        self.context = AppContext(self.storage, None, None)
        self.controllers = []

    def tearDown(self):
        for c in self.controllers:
            c.close(wait=True); c.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.storage.close(); self.temp.cleanup()

    def controller(self):
        from ui_qt.controllers.workspace import WorkspaceController
        self.assertTrue(hasattr(WorkspaceController, 'mapController'), 'Real map is not wired to the workspace snapshot')
        self.assertTrue(hasattr(WorkspaceController, 'detailsController'), 'Asset detail navigation is not connected')
        c = WorkspaceController(self.context, preview_limit=2, state_dir=self.path/'assistant')
        self.controllers.append(c)
        c.initialize(); spin(lambda: not c.operationBusy and not c.busy and bool(c.datasetId))
        return c

    def test_map_all_rows_list_kpis_and_report_use_exact_same_dataset(self):
        c = self.controller(); before = self.repo.snapshot_hash()
        m = c.mapController
        self.assertEqual(c.totalCount, 9); self.assertEqual(c.assets.rowCount(), 2)
        self.assertEqual((m.totalCount, len(m.assetRows)), (9, 9))
        self.assertEqual((m.locatedCount, m.unlocatedCount), (8, 1))
        self.assertEqual((m.datasetId,m.snapshotId,m.snapshotHash), (c.datasetId,c.snapshotId,c.snapshotHash))
        self.assertEqual(m.sourceCounts, c.sourceCounts)
        self.assertEqual(c.detailsController.scopeHash, c.snapshotHash)
        c.generateReport(); spin(lambda:not c.operationBusy)
        # Charts bind the dataset digest. Reports bind the complete list of
        # dataset/chart source records, so their digest is intentionally composite.
        chart = next(a for a in c.artifacts if a['kind'] == 'chart')
        self.assertEqual(chart['dataset_hash'], c.snapshotHash)
        receipt = json.loads(Path(chart['receipt_file']).read_text())
        self.assertEqual(receipt['source_row_count'], 9)
        self.assertEqual(sorted(receipt['data']['values']), [3, 3, 3])
        self.assertTrue(all(c.datasetId in a['source_ids'] for a in c.artifacts))
        self.assertIn(c.snapshotHash, c.reportText)
        self.assertEqual(self.repo.snapshot_hash(), before)

    def test_filter_changes_map_details_scope_and_counts_together(self):
        c = self.controller()
        old_id = next(r['id'] for r in c.fullSnapshot['full_rows'] if r['asset_type']=='road')
        c.selectAsset(old_id); spin(lambda: not c.detailsController.busy)
        self.assertEqual(c.detailsController.assetId, old_id)
        c.refresh('bridge')
        self.assertEqual(c.mapController.totalCount, 0)
        self.assertEqual(c.detailsController.assetId, '')
        spin(lambda:not c.busy)
        self.assertEqual(c.assetTypeFilter, 'bridge')
        self.assertEqual(c.totalCount, 3); self.assertEqual(c.mapController.totalCount, 3)
        self.assertEqual(c.mapController.snapshotHash, c.snapshotHash)
        self.assertEqual(c.detailsController.scopeHash, c.snapshotHash)
        c.selectAsset(old_id); APP.processEvents()
        self.assertEqual(c.detailsController.assetId, '')
        self.assertTrue(c.detailsController.errorText)

    def test_map_selection_routes_to_scoped_details_even_beyond_table_preview(self):
        c = self.controller(); selected=[]; c.assetSelected.connect(selected.append)
        preview_ids={r['id'] for r in c.snapshot['rows']}
        asset=next(r for r in c.fullSnapshot['full_rows'] if r['id'] not in preview_ids)
        c.mapController.selectAsset(asset['id']); spin(lambda:not c.detailsController.busy)
        self.assertEqual(c.detailsController.assetId, asset['id'])
        self.assertEqual(selected[-1], asset['id'])
        self.assertEqual(c.detailsController.details['asset']['id'], asset['id'])

    def test_model_check_is_explicit_read_only_and_keeps_query_and_retrieval_diagnostics(self):
        c=self.controller(); before=self.repo.snapshot_hash(); ident=c.datasetId
        self.assertFalse(c.localModelStatus)
        c.checkLocalModels(); spin(lambda:not c.operationBusy)
        self.assertEqual(c.localModelStatus['status'], 'not_configured')
        self.assertFalse(c.localModelStatus['inference_verified'])
        self.assertEqual(c.datasetId, ident)
        self.assertEqual(c.knowledgeSummary, 'retrieval_mode：尚未检索 · 降级：未判定 · 结果：0')
        self.assertEqual(self.repo.snapshot_hash(), before)

    def test_asset_navigation_labels_render_imported_markup_as_plain_text(self):
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtQuick import QQuickItem, QQuickView
        from PySide6.QtQml import QQmlExpression
        c = self.controller()
        literal = '<b>literal imported asset</b>'
        source_literal = '<b>source</b>' + 'LONG_SOURCE_' * 12
        c.assets.replace([{'id':'presentation-fixture', 'name':literal,
                          'asset_type':'road', 'source_id':source_literal,
                          'external_id':'<b>external</b>'}])
        def visual_items(item):
            yield item
            for child in item.childItems():
                yield from visual_items(child)
        view = QQuickView()
        view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.engine().rootContext().setContextProperty('workspaceController', c)
        view.setSource(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1]/'ui_qt/qml/WorkspaceAssets.qml')))
        try:
            self.assertNotEqual(view.status(), QQuickView.Error)
            view.resize(784, 586); view.show()
            spin(lambda: any(i.property('text') == literal for i in visual_items(view.rootObject())))
            labels = [i for i in visual_items(view.rootObject())
                      if i.property('text') in (literal, source_literal, '<b>external</b>')]
            self.assertGreaterEqual(len(labels), 3)
            for label in labels:
                value = QQmlExpression(view.engine().rootContext(), label, 'Number(textFormat)').evaluate()
                if isinstance(value, tuple): value = value[0]
                self.assertEqual(value, 0, label.property('text'))
            source = next(i for i in labels if i.property('text') == source_literal)
            tip = source.findChild(QObject, 'assetSourceToolTip')
            self.assertIsNotNone(tip)
            self.assertEqual(tip.property('contentItem').property('text'), source_literal)
            contrast = QQmlExpression(view.engine().rootContext(), tip,
                'contentItem.color.toString() === palette.toolTipText.toString()').evaluate()
            self.assertTrue(contrast[0] if isinstance(contrast, tuple) else contrast)
            from PySide6.QtCore import QMetaObject
            from PySide6.QtTest import QTest
            QMetaObject.invokeMethod(tip, 'open'); QTest.qWait(50)
            content = tip.property('contentItem')
            self.assertGreater(content.property('lineCount'), 1)
            self.assertLessEqual(content.property('paintedWidth'), content.width()+1)
        finally:
            view.close(); view.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_close_and_reopen_restores_exact_map_dataset_without_model_or_business_write(self):
        c=self.controller(); c.refresh('tunnel'); spin(lambda:not c.busy)
        expected=(c.datasetId,c.snapshotHash,c.totalCount); before=self.repo.snapshot_hash()
        c.close(wait=True)
        c.selectAsset(c.fullSnapshot['full_rows'][0]['id'])
        self.assertEqual(c.detailsController.assetId,'')
        reopened=self.controller()
        self.assertEqual((reopened.datasetId,reopened.mapController.snapshotHash,reopened.mapController.totalCount),expected)
        self.assertEqual(reopened.assetTypeFilter,'tunnel')
        self.assertEqual(self.repo.snapshot_hash(),before)

if __name__ == '__main__': unittest.main()
