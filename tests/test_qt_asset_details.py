"""T15 scoped history uses disposable databases and UI-thread Qt cleanup."""
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from services.infra import schema
from services.infra.repository import InfraRepository

APP = QGuiApplication.instance() or QGuiApplication([])
ROOT = Path(__file__).resolve().parents[1]


def spin(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        APP.processEvents(); time.sleep(.005)
    assert predicate(), 'Qt detail condition did not arrive'


class AssetDetailsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'business.db'
        self.repo = InfraRepository(self.path); self.repo.migrate()
        self.controllers = []
        with schema.connect(self.path) as conn:
            conn.execute("INSERT INTO infra_sources(id,kind,imported_at,units_description) VALUES('s','simulated','2026-01-01T00:00:00+00:00',?)",
                         (json.dumps({'records':[{'unrelated':'EXPORT-CANARY'}]}),))
            conn.execute("INSERT INTO infra_standards(id,code,edition,title) VALUES('std','TEST','1','Synthetic test only')")
            for asset, kind in [('r','road'),('other','road'),('b','bridge'),('t','tunnel')]:
                conn.execute('INSERT INTO infra_assets(id,asset_type,name,source_id) VALUES(?,?,?,?)', (asset,kind,'Synthetic '+asset,'s'))
                conn.execute('INSERT INTO infra_components(id,asset_id,component_type,name) VALUES(?,?,?,?)', (asset+'c',asset,'section','Component '+asset))
            conn.execute("INSERT INTO infra_components(id,asset_id,component_type,name) VALUES('r-extra','r','lane','Other lane')")
            for index, (asset, component) in enumerate([('r','rc'),('r','rc'),('r','r-extra'),('r',None),('other','otherc')]):
                ident = 'i'+str(index); stamp = f'202{index+1}-01-01T00:00:00+00:00'
                conn.execute('INSERT INTO infra_inspections(id,asset_id,component_id,observed_at,recorded_at,method,source_id,source_record_id) VALUES(?,?,?,?,?,?,?,?)',
                             (ident,asset,component,stamp,stamp,'synthetic','s',ident))
                conn.execute('INSERT INTO infra_observations(id,inspection_id,metric_code,raw_value,raw_unit,value,unit,quality_flag,missing_reason) VALUES(?,?,?,?,?,?,?,?,?)',
                             ('o'+str(index),ident,'iri',0 if index else None,'m/km',0 if index else None,'m/km' if index else None,'valid' if index else 'missing',None if index else 'not measured'))
            result = json.dumps({'metrics':{'RQI':{'status':'partial','value':77,'grade':'good'}},'missing_inputs':['missing survey area'],
                                 'limitations':['Synthetic only'], 'input_snapshot':{'unrelated':'SNAPSHOT-CANARY'}, 'source_counts':{'simulated':2}})
            for ident, component in [('a1','rc'),('a2','rc'),('a3','r-extra')]:
                conn.execute('INSERT INTO infra_assessments VALUES(?,?,?,?,?,?,?,?,?)',
                             (ident,'r',component,'2026-01-01T00:00:00+00:00','std',result,'basis-hash','test/1','partial'))
            for ident, obs in [('a1','o0'),('a1','o1'),('a2','o1')]:
                conn.execute('INSERT INTO infra_assessment_inputs VALUES(?,?)',(ident,obs))
            conn.execute("INSERT INTO infra_forecasts(id,component_id,metric_code,origin_time,horizon_months,model_version,input_hash,values_json,limitations_json,status,result_json) VALUES('f','rc','iri','2026-01-01T00:00:00+00:00',12,'persistence/test','hash','[{\"value\":0,\"unit\":\"m/km\"}]','[\"Synthetic forecast\"]','partial',?)", (result,))
            conn.execute("INSERT INTO infra_forecast_inputs VALUES('f','o1')")
            for ident, component, status in [('m1','rc','approved'),('m2','rc','performed'),('m3',None,'draft')]:
                conn.execute('INSERT INTO infra_maintenance(id,candidate_id,asset_id,component_id,action,currency,status,planned_at,performed_at,quantity,quantity_unit,unit_price,estimated_cost,actual_cost,source_id,source_record_id,proposal_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             (ident,'candidate:'+ident,'r',component,'Synthetic repair','CNY',status,'2026-01-01T00:00:00+00:00',
                              '2026-02-01T00:00:00+00:00' if status=='performed' else None,0,'m2',0,0,None,'s' if status=='performed' else None,
                              'history:'+ident if status=='performed' else None,None if status=='performed' else result))
            conn.execute("INSERT INTO infra_maintenance_assessments VALUES('m1','a1')")
            conn.execute("INSERT INTO infra_maintenance_assessments VALUES('m1','a2')")
            conn.execute("INSERT INTO infra_maintenance_forecasts VALUES('m1','f')")
            conn.execute("UPDATE infra_maintenance SET assumptions_json=? WHERE id='m2'", (json.dumps({
                'kind':'synthetic historical event','effect':'unknown','input_snapshot':{'other':'ASSUMPTION-CANARY'}}),))

    def tearDown(self):
        import shiboken6
        for controller in self.controllers:
            controller.close(wait=True); shiboken6.delete(controller)
        APP.processEvents(); self.temp.cleanup()

    def read(self, *args, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.details'), 'scoped detail reader missing')
        from services.infra.details import load_asset_details
        return load_asset_details(self.path, *args, **kwargs)

    def controller(self, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.controllers.asset_details'), 'detail controller missing')
        from ui_qt.controllers.asset_details import AssetDetailsController
        controller = AssetDetailsController(self.path, **kwargs); self.controllers.append(controller)
        controller.setScope(['r','b','t'], 'query-hash')
        return controller

    def production_analysis(self):
        from infra_maintenance_fixtures import load_physical
        self.path = Path(self.temp.name)/'production-contract.db'
        self.repo = InfraRepository(self.path); self.repo.migrate()
        assessments, forecasts = load_physical(self.repo)
        self.repo.save_analysis(assessments, forecasts, operation_id='details:save-production',
                                expected_hash=self.repo.snapshot_hash())
        return assessments

    def production_day_history(self, timezone='+00:00'):
        from services.infra.imports import prepare_ltpp
        root=Path(self.temp.name)
        observations=root/'observations.jsonl'
        observations.write_text(json.dumps({'RECORD':'one','SECTION':'synthetic-section',
            'OBSERVED':'2024-01-15','IRI':2.4,'IRI_UNIT':'m/km','DISTRESS':'synthetic','SEVERITY':'low'})+'\n')
        history=root/'history.jsonl'
        history.write_text(json.dumps({'EVENT':'h1','SECTION':'synthetic-section','DATE':'2024-07-09','ACTION':'Synthetic repair'})+'\n')
        mapping=json.loads((ROOT/'tests/fixtures/infra/synthetic_ltpp_mapping.json').read_text())
        mapping['history']={'file':str(history),'primary_key':['EVENT'],
            'fields':{'asset_id':'SECTION','action':'ACTION','performed_at':'DATE'},
            'date':{'precision':'day','timezone':timezone,'convention':'start_of_day'}}
        batch=prepare_ltpp(observations,mapping)
        self.assertEqual(batch.errors, [])
        self.repo.apply_import(batch,operation_id='details:production-history',expected_hash=self.repo.snapshot_hash())
        return batch.entities['assets'][0]['id']

    def test_genuine_saved_pci_preserves_physical_basis_and_coefficients(self):
        assessments=self.production_analysis()
        result=self.read('r','c')
        saved=next(r for r in result['histories']['assessments']['rows'] if r['id']==assessments[0].id)
        metrics=saved['metrics']['PCI']
        for field in ('dr_percent','weighted_damage_area_m2','surveyed_area_m2','a0','a1'):
            self.assertIn(field,metrics)
            self.assertEqual(metrics[field],assessments[0].metrics['PCI'][field])
        self.assertAlmostEqual(metrics['dr_percent'],.384)
        self.assertAlmostEqual(metrics['weighted_damage_area_m2'],3.84)
        self.assertNotIn('input_snapshot',json.dumps(result))

    def test_genuine_imported_history_preserves_precision_coverage_and_unknown_cost(self):
        asset=self.production_day_history(); result=self.read(asset)
        row=result['histories']['maintenance']['rows'][0]
        for fact in ('date_precision: day','maintenance_coverage: unknown','cost: unknown','effect: unknown'):
            self.assertIn(fact,row['assumptions'])
        self.assertEqual(row['date_precision'],'day')
        self.assertEqual(row['maintenance_coverage'],'unknown')
        self.assertEqual(row['cost_status'],'unknown')
        self.assertIsNone(row['actual_cost'])
        self.assertNotIn('units_description',json.dumps(result))

    def test_day_source_calendar_date_is_not_replaced_by_utc_anchor_day(self):
        asset=self.production_day_history('+08:00')
        row=self.read(asset)['histories']['maintenance']['rows'][0]
        self.assertEqual(row['performed_at'],'2024-07-08T16:00:00+00:00')
        self.assertIn('source_performed_at',row)
        self.assertEqual(row['source_performed_at'],'2024-07-09')

    def test_production_contract_fields_render_physical_units_and_day_precision(self):
        self.production_analysis(); history_asset=self.production_day_history('+08:00')
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtTest import QTest
        import shiboken6
        c=self.controller(); c.setScope(['r',history_asset],'contract-query')
        c.selectAsset('r'); spin(lambda:not c.busy)
        c.selectComponent('c'); spin(lambda:not c.busy)
        engine=QQmlApplicationEngine(); engine.rootContext().setContextProperty('assetDetailsController',c)
        try:
            engine.loadData(b'import QtQuick\nimport QtQuick.Controls\nimport "'+(ROOT/'ui_qt/qml').as_uri().encode()+b'"\nApplicationWindow { visible:true; width:790; height:540; WorkspaceDetails { anchors.fill:parent } }',QUrl.fromLocalFile(str(ROOT/'tests/detail_contract_host.qml')))
            self.assertTrue(engine.rootObjects()); window=engine.rootObjects()[0]
            tabs=window.findChild(QObject,'detailsHistoryTabs'); tabs.setProperty('currentIndex',1); QTest.qWait(40)
            view=window.findChild(QObject,'detailsHistoryView'); text=view.property('text')
            self.assertIn('损坏率 DR (%)=0.384',text)
            self.assertIn('加权破损面积 (m²)=3.84',text)
            c.selectAsset(history_asset); spin(lambda:not c.busy)
            tabs.setProperty('currentIndex',3); QTest.qWait(40); text=view.property('text')
            self.assertIn('执行日期：2024-07-09（来源按日记录；具体时刻未知）',text)
            self.assertNotIn('执行日期：2024-07-09T00:00:00',text)
            self.assertIn('养护历史覆盖：unknown',text)
            self.assertIn('费用记录：unknown',text)
        finally:
            if engine.rootObjects(): engine.rootObjects()[0].close()
            shiboken6.delete(engine); APP.processEvents()

    def test_atomic_scoped_histories_preserve_units_missing_values_and_all_bases(self):
        before = self.repo.snapshot_hash(); result = self.read('r', 'rc')
        self.assertEqual(result['asset']['id'], 'r')
        self.assertEqual({row['id'] for row in result['components']}, {'rc','r-extra'})
        histories = result['histories']
        self.assertEqual({row['id'] for row in histories['inspections']['rows']}, {'i0','i1'})
        obs = {o['id']:o for r in histories['inspections']['rows'] for o in r['observations']}
        self.assertIsNone(obs['o0']['value']); self.assertEqual(obs['o0']['quality_flag'], 'missing')
        self.assertEqual(obs['o1']['value'], 0); self.assertEqual(obs['o1']['unit'], 'm/km')
        self.assertEqual(histories['assessments']['rows'][0]['missing_inputs'], ['missing survey area'])
        self.assertEqual(histories['maintenance']['total_count'], 2)
        maintenance = next(r for r in histories['maintenance']['rows'] if r['id']=='m1')
        self.assertEqual(maintenance['assessment_ids'], ['a1','a2']); self.assertEqual(maintenance['forecast_ids'], ['f'])
        self.assertEqual(maintenance['estimated_cost'], 0); self.assertIsNone(maintenance['actual_cost'])
        historical = next(r for r in histories['maintenance']['rows'] if r['id']=='m2')
        self.assertIn('kind: synthetic historical event', historical['assumptions'])
        self.assertIn('effect: unknown', historical['assumptions'])
        self.assertNotIn('ASSUMPTION-CANARY', json.dumps(result))
        self.assertEqual(histories['forecasts']['rows'][0]['model_version'], 'persistence/test')
        encoded = json.dumps(result)
        for canary in ('EXPORT-CANARY','SNAPSHOT-CANARY','input_snapshot','proposal_json','result_json'):
            self.assertNotIn(canary, encoded)
        self.assertNotIn('otherc', encoded)
        self.assertEqual(self.repo.snapshot_hash(), before)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_operations').fetchone()[0], 0)

    def test_whole_asset_limit_is_preview_with_full_counts_and_stable_hash(self):
        first = self.read('r', limit=1); full = self.read('r', limit=100)
        self.assertEqual(first['histories']['inspections']['total_count'], 4)
        self.assertEqual(first['histories']['inspections']['returned_count'], 1)
        self.assertEqual(first['histories']['inspections']['source_counts'], {'simulated':4})
        self.assertEqual(first['content_hash'], full['content_hash'])
        self.assertEqual(first['histories']['inspections']['rows'][0]['id'], 'i3')
        self.assertEqual(full['histories']['maintenance']['total_count'], 3)
        self.assertEqual(self.read('b')['histories']['inspections']['total_count'], 0)
        self.assertEqual(self.read('t')['asset']['asset_type'], 'tunnel')

    def test_unknown_cross_asset_and_invalid_parameters_fail_closed(self):
        for args, kwargs in [(('missing',),{}),(('r','otherc'),{}),(('',),{}),(('r',),{'limit':True}),(('r',),{'limit':0}),(('r',),{'limit':10001})]:
            with self.subTest(args=args,kwargs=kwargs), self.assertRaises(ValueError): self.read(*args, **kwargs)
        with self.assertRaises(ValueError): self.read("r' OR 1=1 --")

    def test_one_read_snapshot_survives_concurrent_history_insert(self):
        self.read('r')
        from contextlib import contextmanager
        from services.infra import details
        with sqlite3.connect(self.path) as conn: conn.execute('PRAGMA journal_mode=WAL')
        original = schema.connect; statements=[]; inserted=[]
        @contextmanager
        def tracked(*args, **kwargs):
            self.assertTrue(kwargs.get('read_only'))
            with original(*args, **kwargs) as conn:
                def trace(statement):
                    statements.append(statement)
                    if statement.startswith('SELECT * FROM infra_inspections') and not inserted:
                        with sqlite3.connect(self.path) as writer:
                            writer.execute("INSERT INTO infra_inspections(id,asset_id,component_id,observed_at,recorded_at,method,source_id,source_record_id) VALUES('late','r','rc','2026-03-01T00:00:00+00:00','2026-03-01T00:00:00+00:00','test','s','late')")
                        inserted.append(True)
                conn.set_trace_callback(trace)
                yield conn
        with patch.object(details.schema, 'connect', tracked):
            result=self.read('r')
        self.assertTrue(inserted)
        self.assertEqual(statements.count('BEGIN'), 1)
        self.assertFalse(any(s.startswith(('INSERT','UPDATE','DELETE','CREATE','ALTER')) for s in statements))
        self.assertEqual(result['histories']['inspections']['total_count'], 4)
        self.assertEqual(self.read('r')['histories']['inspections']['total_count'], 5)

    def test_reader_missing_database_and_schema_never_create_or_migrate(self):
        self.read('r')
        from services.infra.details import load_asset_details
        missing = Path(self.temp.name)/'missing.db'
        with self.assertRaises(sqlite3.OperationalError): load_asset_details(missing, 'r')
        self.assertFalse(missing.exists())
        legacy = Path(self.temp.name)/'legacy.db'
        with sqlite3.connect(legacy) as conn: conn.execute('CREATE TABLE old_data(id INTEGER)')
        before = legacy.read_bytes()
        with self.assertRaises(ValueError): load_asset_details(legacy, 'r')
        self.assertEqual(legacy.read_bytes(), before)

    def test_controller_scope_component_navigation_cancel_and_close(self):
        c = self.controller(); selected=[]; c.assetSelected.connect(selected.append)
        c.selectAsset('r'); spin(lambda:not c.busy)
        self.assertEqual(c.details['asset']['id'], 'r'); self.assertEqual(selected, ['r'])
        c.selectComponent('rc'); spin(lambda:not c.busy)
        self.assertEqual(c.componentId, 'rc'); self.assertEqual(c.details['histories']['inspections']['total_count'], 2)
        detached = c.details; detached['asset']['name']='mutated'
        self.assertNotEqual(c.details['asset']['name'], 'mutated')
        c.selectComponent('otherc'); self.assertTrue(c.errorText)
        c.selectAsset('other'); self.assertEqual(c.assetId, '')
        c.selectAsset('r'); spin(lambda:not c.busy)
        self.assertTrue(c.historyHash); self.assertTrue(c.historyAsOf)
        c.setScope(['b'], 'new-query'); self.assertEqual(c.details, {}); self.assertEqual(c.assetId, '')
        c.selectAsset('r'); self.assertTrue(c.errorText)
        c.selectAsset('b'); c.cancel(); self.assertFalse(c.busy)
        c.close(); c.selectAsset('b'); APP.processEvents(); self.assertFalse(c.busy)

    def test_late_read_after_scope_change_cancel_and_close_cannot_update_ui(self):
        self.read('r')
        from services.infra.details import load_asset_details
        for action in ('scope','cancel','close'):
            entered = threading.Event(); release = threading.Event()
            def blocked(*args, **kwargs):
                entered.set(); release.wait(3); return load_asset_details(*args, **kwargs)
            with patch('ui_qt.controllers.asset_details.load_asset_details', side_effect=blocked):
                c = self.controller(); c.selectAsset('r'); self.assertTrue(entered.wait(2))
                if action=='scope': c.setScope(['b'],'new-query')
                elif action=='cancel': c.cancel()
                else: c.close()
                release.set(); c.close(wait=True) if action=='close' else None
                for _ in range(10): APP.processEvents(); time.sleep(.01)
                self.assertEqual(c.details, {}); self.assertFalse(c.busy)

    def test_qml_detail_tabs_plain_text_and_minimum_size_load(self):
        from PySide6.QtQml import QQmlApplicationEngine
        import shiboken6
        c = self.controller(); c.selectAsset('r'); spin(lambda:not c.busy)
        engine = QQmlApplicationEngine(); engine.rootContext().setContextProperty('assetDetailsController', c)
        try:
            engine.loadData(b'import QtQuick\nimport QtQuick.Controls\nimport "'+(ROOT/'ui_qt/qml').as_uri().encode()+b'"\nApplicationWindow { visible:true; width:790; height:540; WorkspaceDetails { anchors.fill:parent } }', QUrl.fromLocalFile(str(ROOT/'tests/detail_host.qml')))
            self.assertTrue(engine.rootObjects()); window=engine.rootObjects()[0]
            from PySide6.QtTest import QTest
            QTest.qWait(50)
            for name in ('assetComponentSelector','inspectionHistoryTab','assessmentHistoryTab','forecastHistoryTab','maintenanceHistoryTab','detailsHistoryView','detailsSnapshotLabel'):
                self.assertIsNotNone(window.findChild(QObject,name),name)
            view=window.findChild(QObject,'detailsHistoryView')
            self.assertGreater(view.property('width'), 300); self.assertGreater(view.property('height'), 150)
            tabs=window.findChild(QObject,'detailsHistoryTabs')
            for index, expected in [(0,('not measured','o0','m/km','规范化值：0')),
                                    (1,('missing survey area','basis-hash','a1','a2')),
                                    (2,('persistence/test','Synthetic forecast','预测','0 m/km')),
                                    (3,('已批准方案','已执行历史','a1、a2','实际费用：未提供'))]:
                tabs.setProperty('currentIndex',index); QTest.qWait(20)
                for token in expected: self.assertIn(token,view.property('text'))
            readers=[o for o in view.findChildren(QObject) if o.property('readOnly') is True]
            self.assertTrue(readers)
            from PySide6.QtQml import QQmlExpression
            self.assertTrue(QQmlExpression(engine.rootContext(),readers[0],'textFormat === 0').evaluate()[0])
            self.assertTrue(QQmlExpression(engine.rootContext(),window.findChild(QObject,'detailsAssetHeader'),'textFormat === 0').evaluate()[0])
            self.assertTrue(QQmlExpression(engine.rootContext(),view,'contentItem.contentHeight > contentItem.height').evaluate()[0])
            scrolled=QQmlExpression(engine.rootContext(),view,
                'contentItem.contentY = Math.max(0,contentItem.contentHeight-contentItem.height)').evaluate()[0]
            self.assertGreater(scrolled, 0)
            c.selectComponent('rc'); spin(lambda:not c.busy); QTest.qWait(20)
            metadata=window.findChild(QObject,'detailsComponentMetadata').property('text')
            self.assertIn('rc',metadata); self.assertIn('section',metadata)
        finally:
            if engine.rootObjects(): engine.rootObjects()[0].close()
            shiboken6.delete(engine); APP.processEvents()


if __name__=='__main__': unittest.main()
