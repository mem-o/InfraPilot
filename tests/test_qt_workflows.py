"""Qt parity workflow contracts; tests use disposable databases and synthetic images."""
import csv
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from PIL import Image
from matplotlib.figure import Figure
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QSize
from services.app_context import AppContext
from services.storage import LocalStorage
from services.infra.repository import InfraRepository
from ui_qt.image_provider import FigureImageProvider
APP=QGuiApplication.instance() or QGuiApplication([])


def spin(predicate, seconds=4):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:
        APP.processEvents(); time.sleep(.005)
    assert predicate(), 'Qt result timed out'


class Detection:
    def __init__(self): self.calls=[]; self.gate=None; self.error=False
    def run_detection(self, scene, path):
        self.calls.append((scene,path))
        if self.gate: self.gate.wait(2)
        if self.error: raise ValueError('invalid image')
        return dict(scene_label=scene, annotated_image=np.zeros((12,18,3),dtype=np.uint8),
                    defect_count=1,max_confidence=.8,avg_confidence=.8,severity_score=96,
                    severity_level='高',dominant_label='裂缝',label_counts={'裂缝':1})


class Workflows(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name); self.storage=LocalStorage(self.path/'business.db')
        self.addCleanup(self.storage.close)
        self.detect=Detection(); self.status=SimpleNamespace(get_status_snapshot=lambda:[dict(name='CPU使用率',status='正常',value='2%',updated_at='now')])
        self.context=AppContext(self.storage,self.detect,self.status)
        self.images=FigureImageProvider(); self.controllers=[]
        self.picture=self.path/'中文 空格.png'; Image.fromarray(np.zeros((20,30,3),dtype=np.uint8)).save(self.picture)
        self.addCleanup(self.close_controllers)
    def close_controllers(self):
        if self.detect.gate: self.detect.gate.set()
        for c in self.controllers: c.close(wait=True)
    def controller(self, module, cls, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.controllers.'+module), 'T7 '+module+' missing')
        c=getattr(__import__('ui_qt.controllers.'+module,fromlist=[cls]),cls)(self.context,self.images,**kwargs)
        self.controllers.append(c); return c
    def inspector(self): return self.controller('inspector','InspectorController')
    def decision(self): return self.controller('decision','DecisionController',output_dir=self.path/'orders')
    def seed(self, **extra):
        return self.storage.save_inspection(dict(scene_type='道路',file_name='test.jpg',dominant_label='crack',severity_score=90,severity_level='高',defect_count=2,**extra))

    def test_named_images_survive_other_window_publication_and_release(self):
        self.assertIn('key',__import__('inspect').signature(self.images.publish).parameters,'Multi-window images need namespaced ownership')
        a=self.images.publish(Figure(figsize=(1,1)),key='a'); b=self.images.publish(Figure(figsize=(1,1)),key='b')
        self.assertFalse(self.images.requestImage(a.split('figures/')[1],QSize(),QSize()).isNull())
        self.images.release('a')
        self.assertTrue(self.images.requestImage(a.split('figures/')[1],QSize(),QSize()).isNull())
        self.assertFalse(self.images.requestImage(b.split('figures/')[1],QSize(),QSize()).isNull())

    def test_admin_settings_validation_persistence_and_timer_close(self):
        c=self.controller('admin','AdminController'); c.activate()
        self.assertEqual(c.refreshInterval,10000); self.assertTrue(c.refreshActive)
        for bad in ('0','-1','1.5','abc'): c.saveBudget(bad)
        self.assertNotEqual(self.storage.get_setting('monthly_budget'),'0')
        c.saveBudget('123'); c.saveThreshold('90')
        self.assertEqual(self.storage.get_setting('monthly_budget'),'123')
        self.assertEqual(self.storage.get_setting('risk_threshold'),'90')
        c.saveThreshold('101'); self.assertEqual(self.storage.get_setting('risk_threshold'),'90')
        spin(lambda:len(c.statusRows)>0); c.close(); self.assertFalse(c.refreshActive)

    def test_inspector_collect_and_detect_captures_scene_path_offline_before_worker(self):
        c=self.inspector(); c.collect(str(self.picture)); c.setScene('桥梁'); c.setOffline(True)
        self.detect.gate=threading.Event(); c.detect()
        c.setScene('道路'); c.setOffline(False); c.collect('/missing.png')
        self.detect.gate.set(); spin(lambda:not c.busy)
        records=self.storage.list_inspections(); self.assertEqual(len(records),1)
        r=records[0]; self.assertEqual(r['scene_type'],'桥梁'); self.assertEqual(r['source_path'],str(self.picture)); self.assertTrue(r['offline_mode'])
        self.assertEqual(self.detect.calls,[('桥梁',str(self.picture))]); self.assertTrue(c.imageUrl)

    def test_inspector_requires_file_and_bad_collect_preserves_valid_file(self):
        c=self.inspector(); c.detect(); self.assertEqual(self.detect.calls,[])
        c.collect(str(self.picture)); c.collect(str(self.path/'bad.jpg'))
        self.assertEqual(c.filePath,str(self.picture)); self.assertTrue(c.messageText)

    def test_inspector_close_during_detection_does_not_save_or_update_new_window(self):
        c=self.inspector(); c.collect(str(self.picture)); self.detect.gate=threading.Event(); c.detect()
        spin(lambda:bool(self.detect.calls)); c.close(); other=self.inspector(); self.detect.gate.set()
        c.close(wait=True); APP.processEvents()
        self.assertEqual(self.storage.list_inspections(),[]); self.assertFalse(other.imageUrl)

    def test_inspector_repeated_detect_and_error_retry(self):
        c=self.inspector(); c.collect(str(self.picture)); self.detect.error=True; c.detect(); c.detect()
        spin(lambda:not c.busy); self.assertEqual(len(self.detect.calls),1); self.assertEqual(self.storage.list_inspections(),[])
        self.detect.error=False; c.detect(); spin(lambda:not c.busy); self.assertEqual(len(self.storage.list_inspections()),1)

    def test_inspector_cancel_late_result_and_reuse(self):
        c=self.inspector(); c.collect(str(self.picture)); self.detect.gate=threading.Event(); c.detect(); spin(lambda:bool(self.detect.calls))
        c.cancel(); self.detect.gate.set(); c._runner.close(wait=True)
        APP.processEvents(); self.assertEqual(self.storage.list_inspections(),[])

    def test_inspector_drop_first_legal_existing_file_chinese_and_spaces(self):
        from PySide6.QtCore import QUrl
        c=self.inspector(); c.dropFiles([QUrl.fromLocalFile(str(self.path/'not.txt')).toString(),QUrl.fromLocalFile(str(self.picture)).toString()])
        self.assertEqual(c.filePath,str(self.picture))

    def test_export_200_limit_bom_device_snapshot_and_chinese_status(self):
        c=self.inspector(); c.collect(str(self.picture)); c.setOffline(True)
        for i in range(205): self.seed(id=f'rec-{i}',status='approved' if i%2 else 'new')
        out=self.path/'导出 记录.csv'; c.exportRecords(str(out)); data=out.read_bytes()
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        rows=list(csv.reader(data.decode('utf-8-sig').splitlines()))
        self.assertIn(['同步模式','离线缓存'],rows); self.assertIn(['最近文件',self.picture.name],rows)
        start=next(i for i,r in enumerate(rows) if r and r[0]=='记录编号')
        self.assertEqual(len(rows[start+1:]),200)
        self.assertTrue(set(r[-1] for r in rows[start+1:])<= {'待处理','已批准'})

    def test_alert_color_matches_legacy_attention_threshold(self):
        c=self.decision(); c.refresh(); self.assertEqual(c.alertColor,'#5F7390')
        self.storage.save_inspection(dict(scene_type='道路',file_name='low.jpg',dominant_label='crack',severity_score=10,severity_level='低',defect_count=1))
        c.refresh(); self.assertEqual(c.alertColor,'#FF9F43')
        self.storage.save_inspection(dict(scene_type='桥梁',file_name='threshold.jpg',dominant_label='crack',severity_score=65,severity_level='中',defect_count=1))
        c.refresh(); self.assertEqual(c.alertColor,'#E75F72')

    def test_decision_empty_disabled_unselected_no_write(self):
        c=self.decision(); c.refresh(); self.assertFalse(c.canApprove); c.requestApproval(''); self.assertEqual(self.storage.list_decisions(),[])
    def test_decision_recent30_alert_top3_trend_threshold_and_budget(self):
        InfraRepository(self.storage.db_path).migrate()
        for i in range(4): self.seed(id=f'high-{i}')
        self.seed(id='old',created_at='2001-01-01 00:00:00')
        self.storage.set_setting('risk_threshold',83); self.storage.set_setting('monthly_budget',120)
        c=self.decision(); c.refresh()
        self.assertEqual(len(c.alertRows),3); self.assertEqual(len(c.snapshot['inspections']),4)
        self.assertEqual(c.threshold,83); self.assertEqual(c.budget,120)
        self.assertEqual(len(c.trend['points']),7)
        self.assertEqual(list(c.figure.axes[0].lines[1].get_ydata()),[83,83])
    def test_decision_confirmation_cancel_close_and_replay_do_not_write(self):
        InfraRepository(self.storage.db_path).migrate(); self.seed(); c=self.decision(); c.refresh()
        plan=c.planRows[0]['plan_id']; c.requestApproval(plan); token=c.confirmationToken
        self.assertTrue(token); self.assertEqual(self.storage.list_decisions(),[])
        c.cancelApproval(); c.confirmApproval(token); self.assertEqual(self.storage.list_decisions(),[])
        c.requestApproval(plan); token=c.confirmationToken; c.close(); c.confirmApproval(token)
        self.assertEqual(self.storage.list_decisions(),[])
    def test_decision_dispatch_once_refresh_and_exports(self):
        InfraRepository(self.storage.db_path).migrate(); self.seed(); c=self.decision(); c.refresh()
        c.requestApproval(c.planRows[0]['plan_id']); token=c.confirmationToken; c.confirmApproval(token); c.confirmApproval(token)
        self.assertEqual(len(self.storage.list_decisions()),1); self.assertFalse(c.canApprove)
        record=self.storage.list_decisions()[0]; self.assertTrue(Path(record['dispatch_text_path']).is_file()); self.assertTrue(Path(record['dispatch_csv_path']).is_file())
    def test_decision_export_failure_not_approved_and_retry_operation_stable(self):
        InfraRepository(self.storage.db_path).migrate(); self.seed(); c=self.decision(); c.refresh(); plan=c.planRows[0]['plan_id']
        with patch('ui_qt.controllers.decision.issue_plan',side_effect=OSError('failed')) as issue:
            c.requestApproval(plan); c.confirmApproval(c.confirmationToken); first=issue.call_args
            c.requestApproval(plan); c.confirmApproval(c.confirmationToken); self.assertEqual(first,issue.call_args)
        self.assertEqual(self.storage.list_decisions(),[])
    def test_decision_stale_snapshot_refuses_dispatch(self):
        InfraRepository(self.storage.db_path).migrate(); self.seed(); c=self.decision(); c.refresh()
        c.requestApproval(c.planRows[0]['plan_id']); token=c.confirmationToken; self.storage.set_setting('risk_threshold',99); c.confirmApproval(token)
        self.assertEqual(self.storage.list_decisions(),[]); self.assertEqual(c.threshold,99)
    def test_chart_style_zoom_and_viewport_republish_without_changing_values(self):
        self.seed(); c=self.decision(); c.refresh(); axis=c.figure.axes[0]
        self.assertEqual(axis.title.get_fontsize(),14)
        self.assertEqual(axis.title.get_color(),'#102033')
        values=list(axis.lines[0].get_ydata()); before=c.imageUrl
        c.setZoom(1.5); self.assertEqual(axis.title.get_fontsize(),21); self.assertNotEqual(c.imageUrl,before)
        c.resizeChart(700,350); self.assertEqual(tuple(c.figure.bbox.size),(700,350)); self.assertEqual(list(axis.lines[0].get_ydata()),values)
        inspector=self.inspector(); inspector.collect(str(self.picture)); before=inspector.imageUrl; inspector.setZoom(1.5)
        self.assertNotEqual(inspector.imageUrl,before)

    def test_migration_requires_confirmation_then_fresh_dispatch_confirmation(self):
        self.seed(); c=self.decision(); c.refresh(); c.requestApproval(c.planRows[0]['plan_id'])
        self.assertEqual(c.confirmationKind,'migration'); self.assertTrue(c.snapshot['needs_migration'])
        c.confirmApproval(c.confirmationToken); self.assertFalse(c.snapshot['needs_migration']); self.assertEqual(self.storage.list_decisions(),[])
        self.assertEqual(c.confirmationToken,''); self.assertTrue(list((self.path/'backups').glob('*.sqlite3')))

if __name__=='__main__': unittest.main()

class RoleRuntimeTests(unittest.TestCase):
    def test_role_home_qml_and_independent_window_lifecycle_zoom(self):
        from PySide6.QtCore import Qt, QCoreApplication, QEvent
        from PySide6.QtTest import QTest
        import ui_qt.app as app
        self.assertTrue(hasattr(app,'create_roles_runtime'),'T7 role QML runtime is missing')
        with tempfile.TemporaryDirectory() as directory:
            storage=LocalStorage(Path(directory)/'temp.db'); InfraRepository(storage.db_path).migrate()
            context=AppContext(storage,Detection(),SimpleNamespace(get_status_snapshot=lambda:[]))
            runtime=app.create_roles_runtime(context,output_dir=Path(directory)/'orders')
            try:
                root=runtime.home; self.assertTrue(root.isVisible()); self.assertEqual(root.objectName(),'legacyHome')
                self.assertIsNotNone(root.property('initialWidth'))
                screen=APP.primaryScreen().size()
                self.assertEqual(root.property('initialWidth'),min(int(screen.width()*.92),int(root.property('baseWidth')*1.48)))
                self.assertEqual(root.property('initialHeight'),min(int(screen.height()*.90),int(root.property('baseHeight')*1.48)))
                first=runtime.open_window('inspector',root); again=runtime.open_window('inspector',root)
                self.assertIs(first,again)
                first.requestActivate(); QTest.qWait(25); old=first.property('zoom')
                QTest.keyClick(first,Qt.Key.Key_Plus,Qt.KeyboardModifier.ControlModifier); APP.processEvents()
                self.assertGreater(first.property('zoom'),old)
                QTest.keyClick(first,Qt.Key.Key_0,Qt.KeyboardModifier.ControlModifier); APP.processEvents(); self.assertEqual(first.property('manualZoom'),1)
                c=runtime.controllers['inspector']; first.close(); APP.processEvents(); self.assertTrue(c._closed)
                second=runtime.open_window('inspector',root); self.assertIsNot(first,second); self.assertFalse(runtime.controllers['inspector']._closed)
                for kind in ('admin','decision'):
                    window=runtime.open_window(kind,root); self.assertTrue(window.isVisible()); APP.processEvents()
                    from PySide6.QtCore import QObject
                    for header in window.findChildren(QObject, 'dataTableHeader'):
                        self.assertLessEqual(header.property('height'), 42, 'Header must not consume the table body')
                    for rows in window.findChildren(QObject, 'dataTableRows'):
                        self.assertGreater(rows.property('height'), 35, 'Data rows must remain visible')
                    window.close(); APP.processEvents()
                engineer=runtime.open_window('engineer',root)
                road=runtime.open_window('road',engineer)
                engineer.close(); APP.processEvents()
                self.assertFalse(road.isVisible(), 'Closing engineer must close its detector')
                self.assertTrue(runtime.controllers['road']._closed)
                for _ in range(5):
                    detector=runtime.open_window('road',root); runtime.controllers['road'].selectFile(str(Path(directory)/'missing.png')); detector.close(); APP.processEvents()
                self.assertFalse(getattr(runtime,'_retired',[]), 'Idle retired controllers must be released')
                self.assertFalse(getattr(runtime,'_components',[]), 'Components must not accumulate')
                root.close(); APP.processEvents()
                self.assertTrue(runtime.controllers['inspector']._closed, 'Closing home must close child controllers')
            finally:
                runtime.close(wait=True); runtime.engine.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete); storage.close()

class LayoutReachabilityTests(unittest.TestCase):
    def test_all_t7_windows_have_reachable_content_at_zoom_extremes(self):
        from PySide6.QtCore import QObject, QCoreApplication, QEvent
        from ui_qt.app import create_roles_runtime
        with tempfile.TemporaryDirectory() as directory:
            storage=LocalStorage(Path(directory)/'temp.db'); InfraRepository(storage.db_path).migrate()
            runtime=create_roles_runtime(AppContext(storage,Detection(),SimpleNamespace(get_status_snapshot=lambda:[])))
            try:
                for kind in ('home','admin','decision','inspector'):
                    window=runtime.home if kind=='home' else runtime.open_window(kind,runtime.home)
                    for zoom in (1.0,1.5,2.0):
                        window.setWidth(window.minimumWidth());window.setHeight(window.minimumHeight());window.setProperty('manualZoom',zoom); __import__('PySide6.QtTest',fromlist=['QTest']).QTest.qWait(60)
                        scroll=window.findChild(QObject,'pageScroll');self.assertIsNotNone(scroll,f'{kind} requires reachable zoomed content')
                        content=window.findChild(QObject,'pageContent')
                        self.assertGreaterEqual(content.property('height'),scroll.property('availableHeight'))
                        self.assertGreater(content.property('width'),0)
                        self.assertGreaterEqual(scroll.property('contentHeight'),content.property('height'),f'{kind}: full page must actually scroll')
                        flickable=scroll.property('contentItem')
                        self.assertGreaterEqual(flickable.property('contentHeight'),content.property('height'))
                        from PySide6.QtCore import QPointF
                        target_name=dict(home='open-engineer',admin='statusTable',inspector='deviceTable',decision='approvePlan')[kind]
                        def visual_items(item):
                            yield item
                            for child in item.childItems():yield from visual_items(child)
                        target=next(item for item in visual_items(window.contentItem()) if item.objectName()==target_name)
                        bottom=target.mapToItem(content,QPointF(0,target.property('height'))).y()
                        flickable.setProperty('contentY',max(0,min(bottom-scroll.property('availableHeight'),scroll.property('contentHeight')-scroll.property('availableHeight'))))
                        __import__('PySide6.QtTest',fromlist=['QTest']).QTest.qWait(60)
                        self.assertLessEqual(target.mapToScene(QPointF(0,target.property('height'))).y(),window.height()-scroll.property('bottomPadding')+1,f'{kind}: last control must scroll into view')
                        self.assertGreaterEqual(target.mapToScene(QPointF()).y(),scroll.property('topPadding')-1)
                        if kind=='decision':
                            approve=window.findChild(QObject,'approvePlan')
                            self.assertGreater(approve.property('height'),30)
                            self.assertLessEqual(content.mapFromItem(approve,__import__('PySide6.QtCore',fromlist=['QPointF']).QPointF(0,approve.property('height'))).y(),content.property('height')+1)
                    if kind!='home':window.close();APP.processEvents()
            finally:
                runtime.close(wait=True);runtime.engine.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);storage.close()

class DefaultViewportTests(unittest.TestCase):
    def test_default_t7_primary_actions_fit_without_scrolling(self):
        from PySide6.QtCore import QObject, QCoreApplication, QEvent
        from ui_qt.app import create_roles_runtime
        with tempfile.TemporaryDirectory() as directory:
            storage=LocalStorage(Path(directory)/'temp.db')
            runtime=create_roles_runtime(AppContext(storage,Detection(),SimpleNamespace(get_status_snapshot=lambda:[])))
            try:
                for kind in ('home','admin','decision','inspector'):
                    window=runtime.home if kind=='home' else runtime.open_window(kind,runtime.home)
                    window.setWidth(1180);window.setHeight(812);APP.processEvents()
                    content=window.findChild(QObject,'pageContent');page=window.findChild(QObject,'pageScroll')
                    self.assertLessEqual(content.property('height'),page.property('availableHeight')+1,kind)
                    if kind=='admin':
                        left=window.findChild(QObject,'capabilityCard');right=window.findChild(QObject,'configCard')
                        self.assertIsNotNone(left);self.assertIsNotNone(right)
                        self.assertLess(right.property('width'),left.property('width')*.4)
                    if kind!='home':window.close();APP.processEvents()
            finally:
                runtime.close(wait=True);runtime.engine.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);storage.close()
