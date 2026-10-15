"""Map transformation, frozen-snapshot and real-Qt contract tests; offline only."""
import importlib.util
import json
import math
import os
from pathlib import Path
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from PySide6.QtGui import QGuiApplication
from services.infra.contracts import content_hash
APP = QGuiApplication.instance() or QGuiApplication([])
ROOT = Path(__file__).resolve().parents[1]


def dataset(rows):
    query={'entity':'assets','filters':{},'group_by':[], 'aggregates':{},'order_by':['id'],'limit':1}
    snapshot={'id':'snap-1','rows':rows[:1], 'total_count':len(rows),'returned_count':min(1,len(rows)),
              'filters':{},'source_counts':{'simulated':len(rows)},'as_of':'2026-10-15T00:00:00Z'}
    snapshot['content_hash']=content_hash({'entity':'assets','filters':{},'group_by':[],
                                        'aggregates':{},'rows':rows,'source_counts':snapshot['source_counts']})
    return {'snapshot':snapshot,'full_rows':rows,'query':query,'result_rows':rows,'statistics':{}}


def asset(ident='a', geometry=None, crs='EPSG:4326'):
    return {'id':ident,'name':ident,'asset_type':'road','source_id':'source','external_id':ident,
            'geometry_json':json.dumps(geometry) if geometry is not None else None,'crs':crs}


def spin(predicate, seconds=3):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:
        APP.processEvents(); time.sleep(.005)
    assert predicate(), 'Qt result did not arrive'


class MapTests(unittest.TestCase):
    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.map_data'), 'T15 map transformation missing')
        from ui_qt import map_data
        return map_data

    def controller(self):
        self.module()
        from ui_qt.controllers.map import WorkspaceMapController
        controller=WorkspaceMapController(); self.addCleanup(lambda:controller.close(wait=True))
        return controller

    def test_known_coordinate_conversion_and_invalid_crs(self):
        module=self.module()
        self.assertEqual(module.to_wgs84(116.4,39.9,'WGS84'),(116.4,39.9))
        # Independent PROJ manual example: 2°E,49°N -> 222638.98,6274861.39 m.
        lon,lat=module.to_wgs84(222638.98,6274861.39,'EPSG:3857')
        self.assertAlmostEqual(lon,2,places=6); self.assertAlmostEqual(lat,49,places=6)
        self.assertEqual(module.to_wgs84(0,0,'EPSG:3857'),(0,0))
        for values in [(0,0,'GCJ-02'),(0,91,'EPSG:4326'),(True,0,'EPSG:4326'),
                       (math.nan,0,'EPSG:4326'),(0,1e300,'EPSG:3857')]:
            with self.assertRaises(ValueError):module.to_wgs84(*values)

    def test_mercator_world_edges_produce_exact_valid_qt_points_and_lines(self):
        from PySide6.QtPositioning import QGeoCoordinate
        module=self.module()
        rows=[]
        for sign in (-1,1):
            x=sign*module.MERCATOR_LIMIT
            lon,lat=module.to_wgs84(x,0,'EPSG:3857')
            self.assertEqual(lon,sign*180.0)
            self.assertTrue(QGeoCoordinate(lat,lon).isValid())
            rows.append(asset(str(sign),{'type':'Point','coordinates':[x,0]},'EPSG:3857'))
            rows.append(asset('line'+str(sign),{'type':'LineString','coordinates':[[x,0],[x,100]]},'EPSG:3857'))
            with self.assertRaises(ValueError):module.to_wgs84(math.nextafter(x,math.copysign(math.inf,x)),0,'EPSG:3857')
        controller=self.controller();controller.setSnapshot(dataset(rows),'boundary')
        self.assertEqual(controller.locatedCount,4);self.assertEqual(controller.unlocatedCount,0)
        for point in controller.markers+[point for line in controller.lines for point in line['path']]:
            self.assertTrue(QGeoCoordinate(point['latitude'],point['longitude']).isValid())

    def test_full_rows_identity_missing_geometry_and_detachment(self):
        controller=self.controller()
        data=dataset([asset('a',{'type':'Point','coordinates':[116.4,39.9]}),
                      asset('b',{'type':'LineString','coordinates':[[116.4,39.9],[116.401,39.901]]}),
                      asset('c'),asset('d',{'type':'Point','coordinates':[0,0]},'GCJ-02')])
        controller.setSnapshot(data,'dataset-1')
        self.assertEqual(controller.totalCount,4)
        self.assertEqual(controller.locatedCount,2); self.assertEqual(controller.unlocatedCount,2)
        self.assertEqual(controller.snapshotId,'snap-1'); self.assertEqual(controller.datasetId,'dataset-1')
        self.assertEqual(controller.snapshotHash,data['snapshot']['content_hash'])
        self.assertEqual(len(controller.markers),1); self.assertEqual(len(controller.lines),1)
        self.assertEqual({r['asset_id'] for r in controller.unlocatedAssets},{'c','d'})
        data['full_rows'].clear(); self.assertEqual(controller.totalCount,4)
        controller.clear(); self.assertEqual(controller.totalCount,0); self.assertEqual(controller.markers,[])

    def test_tampered_or_incomplete_snapshot_is_cleared(self):
        controller=self.controller(); data=dataset([asset()])
        data['full_rows'][0]['name']='changed'
        controller.setSnapshot(data,'x')
        self.assertTrue(controller.errorText); self.assertEqual(controller.totalCount,0)

    def test_empty_data_and_no_invented_centroid_or_unknown_geometry(self):
        controller=self.controller(); controller.setSnapshot(dataset([]),'empty')
        self.assertEqual(controller.totalCount,0); self.assertFalse(controller.errorText)
        controller.setSnapshot(dataset([asset('p',{'type':'Polygon','coordinates':[[[0,0],[1,1],[0,0]]]})]),'p')
        self.assertEqual(controller.markers,[]); self.assertEqual(controller.unlocatedCount,1)
        self.assertIn('geometry',controller.unlocatedAssets[0]['reason'])

    def test_provider_config_is_validated_and_network_is_explicit(self):
        controller=self.controller()
        self.assertEqual(controller.effectiveProvider,'itemsoverlay'); self.assertFalse(controller.onlineEnabled)
        controller.configure('osm','EPSG:3857','Example provider','https://example.invalid/tiles/')
        self.assertFalse(controller.onlineEnabled); self.assertEqual(controller.effectiveProvider,'itemsoverlay')
        controller.setOnlineEnabled(True); self.assertTrue(controller.onlineEnabled)
        controller.setOnlineEnabled(False); self.assertFalse(controller.onlineEnabled)
        for config in [('unknown','EPSG:4326','',''),('osm','EPSG:4326','','https://example.invalid/'),
                       ('osm','EPSG:4326','x','http://example.invalid/'),
                       ('osm','EPSG:4326','x','https://key@example.invalid/')]:
            controller.configure(*config); self.assertTrue(controller.errorText); self.assertFalse(controller.onlineEnabled)

    def test_replay_matches_exact_assets_has_utc_media_and_stops_on_clear(self):
        controller=self.controller()
        from services.infra.vehicle import prepare_vehicle
        recording=ROOT/'tests/fixtures/vehicle/simulated-recording.jsonl'
        mapping=ROOT/'tests/fixtures/vehicle/mapping.json'
        batch=prepare_vehicle(recording,mapping=json.loads(mapping.read_text()))
        controller.setSnapshot(dataset(batch.entities['assets']),'vehicle-snapshot')
        controller.loadReplay(str(recording),str(mapping)); spin(lambda:not controller.replayBusy)
        self.assertEqual(controller.replayCount,3); self.assertEqual(controller.replayExcludedCount,0)
        self.assertEqual([r['source_record_id'] for r in controller.replayRecords],['start','middle','after'])
        self.assertEqual(controller.replaySummary['source_kind'],'simulated')
        self.assertEqual(controller.currentRecord['evidence_status'],'not_provided')
        controller.seekReplay(2); self.assertEqual(controller.currentRecord['source_record_id'],'after')
        controller.stopReplay(); self.assertEqual(controller.replayIndex,0)
        controller.playReplay(); self.assertTrue(controller.replayPlaying)
        controller.pauseReplay(); self.assertFalse(controller.replayPlaying)
        controller.clear(); self.assertEqual(controller.replayCount,0); self.assertFalse(controller.replayPlaying)
        controller.setSnapshot(dataset([asset('different')]),'unmatched')
        controller.loadReplay(str(recording),str(mapping)); spin(lambda:not controller.replayBusy)
        self.assertEqual(controller.replayCount,0); self.assertEqual(controller.replayExcludedCount,3)
        self.assertFalse(controller.trackLines)

    def test_same_asset_click_reopens_details_and_cancel_load_suppresses_result(self):
        controller=self.controller(); controller.setSnapshot(dataset([asset()]),'x')
        selected=[]; controller.assetSelected.connect(selected.append)
        controller.selectAsset('a'); controller.selectAsset('a')
        self.assertEqual(selected,['a','a'])
        controller.loadReplay(str(ROOT/'tests/fixtures/vehicle/simulated-recording.jsonl'),'')
        controller.cancelReplayLoad(); APP.processEvents()
        self.assertFalse(controller.replayBusy); self.assertEqual(controller.replayCount,0)
        self.assertIn('取消',controller.replayError)

    def test_track_gaps_and_components_do_not_create_fabricated_segments(self):
        module=self.module()
        def record(component,lon=None):
            return {'asset_ref':'a','component_ref':component,'direction':'up','lane':'1',
                    'longitude':lon,'latitude':39.9 if lon is not None else None,
                    'crs':'EPSG:4326' if lon is not None else None}
        self.assertEqual(module.replay_tracks([record('c',116.4),record('c'),record('c',116.5)]),[])
        self.assertEqual(module.replay_tracks([record('c',116.4),record('other',116.5)]),[])
        self.assertEqual(len(module.replay_tracks([record('c',116.4),record('c',116.5)])),1)

    def test_replay_clock_pause_resume_and_terminal_state(self):
        from unittest.mock import patch
        from services.infra.vehicle import prepare_vehicle
        controller=self.controller()
        recording=ROOT/'tests/fixtures/vehicle/simulated-recording.jsonl'
        mapping=ROOT/'tests/fixtures/vehicle/mapping.json'
        batch=prepare_vehicle(recording,mapping=json.loads(mapping.read_text()))
        controller.setSnapshot(dataset(batch.entities['assets']),'clock')
        controller.loadReplay(str(recording),str(mapping));spin(lambda:not controller.replayBusy)
        with patch('ui_qt.controllers.map.time.monotonic',return_value=100) as now:
            controller.playReplay();now.return_value=101.2;controller._tick()
            self.assertEqual(controller.replayIndex,1)
            controller.pauseReplay();self.assertFalse(controller.replayPlaying)
            now.return_value=200;controller.playReplay()
            now.return_value=200.81;controller._tick()
            self.assertEqual(controller.replayIndex,2);self.assertFalse(controller.replayPlaying)
            controller.seekReplay(0);self.assertEqual(controller.replayIndex,0)

    def test_cancelled_background_load_cannot_deliver_late_records(self):
        from threading import Event
        from unittest.mock import patch
        controller=self.controller();controller.setSnapshot(dataset([asset()]),'cancel')
        started=Event();release=Event()
        def delayed(payload,cancel,progress):
            started.set();release.wait(2)
            return {'records':[{'asset_ref':'a','elapsed_seconds':0}], 'summary':{}}
        with patch('ui_qt.controllers.map._read_replay',delayed):
            controller.loadReplay('unused','');self.assertTrue(started.wait(1))
            controller.cancelReplayLoad();release.set()
            spin(lambda:not controller._runner._state.pending)
            APP.processEvents();self.assertEqual(controller.replayRecords,[])
            self.assertFalse(controller.replayBusy)

    def test_full_main_dispatches_timers_and_renders_map_after_hidden_page(self):
        import subprocess
        import sys
        import textwrap
        import tempfile
        script=textwrap.dedent("""
            import json,sys
            from pathlib import Path
            ROOT=Path(sys.argv[1]);sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtCore import QTimer,QObject,QPointF,QCoreApplication,QEvent
            from PySide6.QtPositioning import QGeoCoordinate
            app=QGuiApplication([])
            from test_qt_workspace_map import dataset,asset
            from main_qt import preview_context
            from ui_qt.app import create_runtime
            with preview_context() as context:
                runtime=create_runtime(context)
                window=runtime.engine.rootObjects()[0]
                pages=window.findChild(QObject,'workspacePages')
                def verify():
                    item=window.findChild(QObject,'workspaceQtLocationMap')
                    assert item.property('mapReady')
                    assert item.width()>240 and item.height()>=220
                    assert runtime.controller.mapController.locatedCount==1
                    image=window.grabWindow()
                    point=item.mapToScene(QPointF(item.width()/2,item.height()/2))
                    ratio=image.devicePixelRatio()
                    color=image.pixelColor(round(point.x()*ratio),round(point.y()*ratio)).name()
                    assert color=='#12708a', color
                    print('full Main timer and real map rendering passed',flush=True)
                    app.quit()
                def show_map():
                    if runtime.controller.busy or runtime.controller.operationBusy or not runtime.controller.datasetId:
                        QTimer.singleShot(20,show_map)
                        return
                    runtime.controller.mapController.setSnapshot(dataset([
                        asset('point',{'type':'Point','coordinates':[116.4,39.9]})]),'full-main')
                    pages.setProperty('currentIndex',5)
                    QTimer.singleShot(150,hide_map)
                def hide_map():
                    pages.setProperty('currentIndex',0)
                    QTimer.singleShot(50,reshow_map)
                def reshow_map():
                    pages.setProperty('currentIndex',5)
                    QTimer.singleShot(100,verify)
                QTimer.singleShot(100,show_map)
                app.exec()
                runtime.close(wait=True);window.close()
                runtime.engine.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        """)
        with tempfile.TemporaryDirectory() as temp:
            result=subprocess.run([sys.executable,'-c',script,str(ROOT)],cwd=ROOT,
                env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software',
                     'XDG_CACHE_HOME':temp,'MPLCONFIGDIR':temp},
                capture_output=True,text=True,timeout=6)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('full Main timer and real map rendering passed',result.stdout)

    def test_hidden_fresh_snapshot_fits_all_once_and_scope_replacement_has_no_fade(self):
        import subprocess,sys,textwrap,tempfile
        script=textwrap.dedent("""
            import json,sys
            from pathlib import Path
            ROOT=Path(sys.argv[1]);sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtCore import QTimer,QObject,QMetaObject,Q_ARG,QCoreApplication,QEvent
            from PySide6.QtQml import QQmlExpression,QQmlEngine
            from PySide6.QtPositioning import QGeoCoordinate
            app=QGuiApplication([])
            from test_qt_workspace_map import dataset,asset
            from main_qt import preview_context
            from ui_qt.app import create_runtime
            points=[[116.4,39.9],[116.41,39.91],[117.4,40.0],[115.4,38.9]]
            with preview_context() as context:
                runtime=create_runtime(context);window=runtime.engine.rootObjects()[0]
                pages=window.findChild(QObject,'workspacePages')
                item=window.findChild(QObject,'workspaceQtLocationMap')
                saved=[]
                def evaluate(expression):
                    return QQmlExpression(QQmlEngine.contextForObject(item),item,expression).evaluate()[0]
                def load_hidden():
                    if runtime.controller.busy or runtime.controller.operationBusy or not runtime.controller.datasetId:
                        QTimer.singleShot(20,load_hidden);return
                    runtime.controller.mapController.setSnapshot(dataset([
                        asset(str(i),{'type':'Point','coordinates':point}) for i,point in enumerate(points)]),'hidden-first')
                    QTimer.singleShot(200,show)
                def show():
                    pages.setProperty('currentIndex',5);QTimer.singleShot(150,verify_fit)
                def verify_fit():
                    assert item.property('mapReady')
                    assert item.property('zoomLevel')>4, 'fresh hidden snapshot never fitted'
                    assert abs(item.property('center').longitude()-116.4)<.01
                    for lon,lat in points:
                        projected=json.loads(evaluate('JSON.stringify(fromCoordinate(QtPositioning.coordinate('+str(lat)+','+str(lon)+'),false))'))
                        assert 0<=projected['x']<=item.width() and 0<=projected['y']<=item.height(), projected
                    QMetaObject.invokeMethod(item,'pan',Q_ARG(int,75),Q_ARG(int,25))
                    saved.extend([item.property('center').longitude(),item.property('center').latitude(),item.property('zoomLevel')])
                    pages.setProperty('currentIndex',0);QTimer.singleShot(50,reshow)
                def reshow():
                    pages.setProperty('currentIndex',5);QTimer.singleShot(100,verify_preserved)
                def verify_preserved():
                    assert abs(item.property('center').longitude()-saved[0])<1e-9
                    assert abs(item.property('center').latitude()-saved[1])<1e-9
                    assert item.property('zoomLevel')==saved[2]
                    runtime.controller.mapController.setSnapshot(dataset([
                        asset('scope-new',{'type':'Point','coordinates':[116.4,39.9]})]),'scope-new')
                    QTimer.singleShot(30,verify_scope)
                def verify_scope():
                    ids=json.loads(evaluate('JSON.stringify(mapItems.filter(function(i) { return i.assetId !== undefined }).map(function(i) { return i.assetId }))'))
                    assert ids==['scope-new'], ids
                    print('first fit, preserved pan and atomic scope passed',flush=True);app.quit()
                QTimer.singleShot(100,load_hidden);app.exec()
                runtime.close(wait=True);window.close();runtime.engine.deleteLater()
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        """)
        with tempfile.TemporaryDirectory() as temp:
            result=subprocess.run([sys.executable,'-c',script,str(ROOT)],cwd=ROOT,
                env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software',
                     'XDG_CACHE_HOME':temp,'MPLCONFIGDIR':temp},capture_output=True,text=True,timeout=6)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('first fit, preserved pan and atomic scope passed',result.stdout)

    def test_imported_markup_is_literal_and_makes_zero_image_requests_offline(self):
        from http.server import BaseHTTPRequestHandler,HTTPServer
        from threading import Thread
        from PySide6.QtCore import QObject,Property,Signal,Slot,QUrl,QPointF,QPoint,Qt,QCoreApplication,QEvent
        from PySide6.QtQuick import QQuickView
        from PySide6.QtTest import QTest
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path);self.send_response(404);self.end_headers()
            def log_message(self,*args):pass
        server=HTTPServer(('127.0.0.1',0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        hostile=f'<img src="http://127.0.0.1:{server.server_port}/imported.png"> <b>literal</b>'
        class Workspace(QObject):
            changed=Signal()
            @Property(str,notify=changed)
            def assetTypeFilter(self):return 'all'
            @Property(str,notify=changed)
            def sourceSummary(self):return hostile
            @Property(str,notify=changed)
            def errorText(self):return ''
            @Property(bool,notify=changed)
            def busy(self):return False
            @Slot(str)
            def refresh(self,key):pass
            @Slot()
            def cancelQuery(self):pass
        controller=self.controller();workspace=Workspace()
        row=asset('hostile',{'type':'Point','coordinates':[116.4,39.9]});row['name']=hostile;row['source_id']=hostile
        controller.setSnapshot(dataset([row]),'literal-dataset')
        controller.configure('itemsoverlay','EPSG:4326',hostile,'')
        view=QQuickView();view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.engine().rootContext().setContextProperty('mapController',controller)
        view.engine().rootContext().setContextProperty('workspaceController',workspace)
        view.setSource(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/WorkspaceMap.qml')))
        try:
            self.assertNotEqual(view.status(),QQuickView.Error,str(view.errors()))
            view.resize(900,700);view.show()
            item=view.rootObject().findChild(QObject,'workspaceQtLocationMap')
            spin(lambda:item.property('mapReady'))
            deadline=time.monotonic()+.15
            while time.monotonic()<deadline:APP.processEvents()
            point=item.mapToScene(QPointF(item.width()/2,item.height()/2))
            QTest.mouseMove(view,QPoint(round(point.x()),round(point.y())))
            deadline=time.monotonic()+.9
            while time.monotonic()<deadline:APP.processEvents();time.sleep(.005)
            self.assertEqual(requests,[],'Imported text must never load image URLs')
            visual_items=[]
            def collect(item):
                visual_items.append(item)
                for child in item.childItems():collect(child)
            collect(view.contentItem())
            literal_labels=[obj for obj in visual_items
                            if isinstance(obj.property('text'),str) and hostile in obj.property('text')
                            and obj.metaObject().indexOfProperty('textFormat')>=0]
            self.assertGreaterEqual(len(literal_labels),3)
            from PySide6.QtQml import QQmlExpression,QQmlEngine
            for obj in literal_labels:
                value=QQmlExpression(QQmlEngine.contextForObject(obj),obj,'Number(textFormat)').evaluate()
                self.assertEqual(value[0] if isinstance(value,tuple) else value,0)
            self.assertFalse(controller.onlineEnabled)
        finally:
            view.close();view.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);APP.processEvents()
            server.shutdown();thread.join();server.server_close()

    def test_real_qml_map_minimum_allocation_fit_selection_and_zoom(self):
        from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, Qt, QPoint, QPointF, QMetaObject, QCoreApplication, QEvent
        from PySide6.QtQuick import QQuickView
        from PySide6.QtPositioning import QGeoCoordinate
        from PySide6.QtTest import QTest
        class Workspace(QObject):
            changed=Signal()
            @Property(str,notify=changed)
            def assetTypeFilter(self):return 'all'
            @Property(str,notify=changed)
            def sourceSummary(self):return '模拟 2'
            @Property(str,notify=changed)
            def errorText(self):return ''
            @Property(bool,notify=changed)
            def busy(self):return False
            @Slot(str)
            def refresh(self,key):pass
            @Slot()
            def cancelQuery(self):pass
        controller=self.controller(); workspace=Workspace()
        controller.setSnapshot(dataset([asset('a',{'type':'Point','coordinates':[116.4,39.9]}),
            asset('b',{'type':'LineString','coordinates':[[116.398,39.899],[116.402,39.901]]})]),'real-qml')
        view=QQuickView(); view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.engine().rootContext().setContextProperty('mapController',controller)
        view.engine().rootContext().setContextProperty('workspaceController',workspace)
        view.setSource(QUrl.fromLocalFile(str(ROOT/'ui_qt/qml/WorkspaceMap.qml')))
        try:
            self.assertNotEqual(view.status(),QQuickView.Error,str(view.errors()))
            view.resize(784,586);view.show()
            item=view.rootObject().findChild(QObject,'workspaceQtLocationMap')
            spin(lambda:item.property('mapReady'))
            # Wait through deferred map item creation and automatic initial fit.
            deadline=time.monotonic()+.15
            while time.monotonic()<deadline:APP.processEvents()
            self.assertAlmostEqual(item.property('center').longitude(),116.4,places=3)
            self.assertGreater(item.width(),240);self.assertGreaterEqual(item.height(),220)
            self.assertIsNone(view.rootObject().findChild(QObject,'configuredBasemap'))
            before=item.property('zoomLevel')
            QMetaObject.invokeMethod(view.rootObject().findChild(QObject,'mapZoomIn'),'click')
            self.assertGreater(item.property('zoomLevel'),before)
            selected=[];controller.assetSelected.connect(selected.append)
            point=item.mapToScene(QPointF(item.width()/2,item.height()/2))
            QTest.mouseClick(view,Qt.LeftButton,Qt.NoModifier,QPoint(round(point.x()),round(point.y())))
            QTest.mouseClick(view,Qt.LeftButton,Qt.NoModifier,QPoint(round(point.x()),round(point.y())))
            self.assertEqual(selected,['a','a'])
        finally:
            view.close();view.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);APP.processEvents()

    def test_close_discards_pending_replay_and_new_work(self):
        controller=self.controller(); controller.setSnapshot(dataset([asset()]),'x')
        controller.loadReplay(str(ROOT/'tests/fixtures/vehicle/simulated-recording.jsonl'),'')
        controller.close(wait=True); APP.processEvents()
        self.assertFalse(controller.replayBusy); self.assertFalse(controller.replayPlaying)
        controller.setSnapshot(dataset([asset('new')]),'new')
        self.assertNotEqual(controller.datasetId,'new')

if __name__=='__main__':unittest.main()
