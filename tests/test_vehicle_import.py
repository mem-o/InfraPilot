"""Recorded synthetic vehicle rows; no genuine protocol or business DB claims."""
import csv
from copy import deepcopy
from dataclasses import replace
import importlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from services.infra.repository import InfraRepository


def mapping():
    names = ['source_record_id', 'observed_at', 'asset_id', 'asset_type', 'component_id',
             'component_type', 'longitude', 'latitude', 'crs', 'chainage', 'chainage_unit',
             'direction', 'lane', 'metric', 'value', 'unit', 'quality', 'evidence_path',
             'media_captured_at', 'raw_label', 'raw_severity', 'calibration_status', 'calibration_ref', 'record_kind']
    return {'mapping_version': 1, 'source': {'id': 'synthetic-vehicle-1', 'kind': 'simulated',
        'dataset_version': 'recorded-demo/1', 'uri': 'synthetic:vehicle',
        'acquired_at': '2025-02-01T00:00:00Z'}, 'fields': {n:n for n in names},
        'date': {'precision':'instant'}, 'media_tolerance_seconds': 1}


def row(**changes):
    result = dict(source_record_id='r1', observed_at='2025-01-01T08:00:00+08:00',
        asset_id='A', asset_type='road', component_id='C', component_type='pavement',
        longitude=116.4, latitude=39.9, crs='EPSG:4326', direction='up', lane='L1',
        metric='iri', value=2, unit='m/km', quality='valid', evidence_path='',
        calibration_status='calibrated', calibration_ref='synthetic:calibration',
        record_kind='measurement', raw_label='原始纵向裂缝', raw_severity='厂家等级3')
    result.update(changes)
    return result


class VehicleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'中文检测车'; self.path.mkdir()

    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.vehicle'), 'T16 vehicle adapter is missing')
        return importlib.import_module('services.infra.vehicle')

    def write(self, rows, suffix='.jsonl'):
        path = self.path/('录制记录'+suffix)
        if suffix == '.csv':
            keys = sorted(set().union(*(r.keys() for r in rows)))
            with path.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, keys); writer.writeheader(); writer.writerows(rows)
        else:
            path.write_text('\n'.join(json.dumps(r,ensure_ascii=False) for r in rows)+'\n')
        return path

    def prepare(self, rows, config=None, suffix='.jsonl'):
        return self.api().prepare_vehicle(self.write(rows,suffix), mapping=config or mapping())

    def trace(self, batch):
        return json.loads(batch.source['units_description'])

    def test_csv_and_jsonl_chinese_mapping_preserve_source_and_normalize(self):
        for suffix in ('.csv','.jsonl'):
            with self.subTest(suffix=suffix):
                batch = self.prepare([row(value=100,unit='in/mile')], suffix=suffix)
                self.assertEqual(batch.errors,[])
                self.assertAlmostEqual(batch.entities['observations'][0]['value'],1.5782828282828283)
                self.assertEqual(batch.entities['inspections'][0]['observed_at'],'2025-01-01T00:00:00+00:00')
                trace = self.trace(batch)['records'][0]
                self.assertEqual(trace['longitude'],116.4); self.assertEqual(trace['latitude'],39.9)
                self.assertEqual(trace['raw_label'],'原始纵向裂缝')
                self.assertEqual(trace['raw_severity'],'厂家等级3')
                self.assertEqual(trace['calibration_status'],'calibrated')
                self.assertIsNone(batch.entities['observations'][0]['severity_class'])
                self.assertEqual(batch.computed_hash(),batch.content_hash)

    def test_custom_fields_mapping_and_detached_metadata(self):
        config = mapping(); config['fields']['value']='测值'
        raw = row(); raw['测值']=raw.pop('value')
        batch = self.prepare([raw],config); before=batch.to_dict()
        config['source']['id']='changed'; raw['测值']=999
        self.assertEqual(batch.to_dict(),before)
        self.assertEqual(batch.entities['observations'][0]['value'],2)

    def test_replay_orders_utc_and_links_trajectory_media_time(self):
        media=self.path/'路面.jpg'; media.write_bytes(b'synthetic-image-bytes')
        records=[row(source_record_id='late',observed_at='2025-01-01T00:00:02Z'),
                 row(source_record_id='first',evidence_path='路面.jpg',media_captured_at='2025-01-01T00:00:00Z'),
                 row(source_record_id='mid',observed_at='2025-01-01T01:00:01+01:00',longitude=116.401)]
        path=self.write(records); emitted=[]
        result=self.api().replay_vehicle(path,on_record=emitted.append,mapping=mapping())
        self.assertEqual([r['source_record_id'] for r in emitted],['first','mid','late'])
        self.assertEqual([r['elapsed_seconds'] for r in emitted],[0,1,2])
        self.assertEqual(emitted[0]['evidence_status'],'available')
        self.assertEqual(emitted[1]['longitude'],116.401)
        self.assertEqual(result['emitted'],3); self.assertEqual(result['rejected'],0)
        self.assertEqual(result['source_kind'],'simulated')

    def test_canonical_replay_without_mapping_is_explicitly_simulated(self):
        emitted=[]; result=self.api().replay_vehicle(self.write([row()]),on_record=emitted.append)
        self.assertEqual(result['source_kind'],'simulated'); self.assertEqual(len(emitted),1)

    def test_missing_media_remains_missing_not_silent_evidence(self):
        batch=self.prepare([row(evidence_path='missing.jpg')])
        self.assertEqual(batch.errors,[]); self.assertEqual(batch.entities['evidence'],[])
        self.assertEqual(self.trace(batch)['records'][0]['evidence_status'],'missing')
        observation=batch.entities['observations'][0]
        self.assertIsNone(observation['evidence_id']); self.assertEqual(observation['quality_flag'],'unverified')

    def test_missing_measurement_is_null_not_zero(self):
        batch=self.prepare([row(value=None)])
        self.assertEqual(batch.errors,[])
        self.assertIsNone(batch.entities['observations'][0]['value'])
        self.assertEqual(batch.entities['observations'][0]['quality_flag'],'missing')

    def test_invalid_units_crs_coordinates_dates_and_ownership_are_quarantined(self):
        cases=[{'unit':'feetish'},{'crs':'GCJ-02'},{'longitude':181},{'latitude':-91},
               {'latitude':None},{'observed_at':'2025-01-01T00:00:00'},
               {'component_id':''},{'asset_type':'building'},{'value':float('inf')},
               {'quality':'invented'},{'record_kind':'unknown'},{'calibration_status':'invented'}]
        for changes in cases:
            with self.subTest(changes=changes):
                batch=self.prepare([row(**changes)])
                self.assertTrue(batch.errors); self.assertEqual(batch.entities['inspections'],[])

    def test_chainage_units_require_lane_direction_and_no_implicit_crs(self):
        good=row(longitude=None,latitude=None,crs=None,chainage=1.25,chainage_unit='km')
        batch=self.prepare([good]); self.assertEqual(batch.errors,[])
        self.assertEqual(batch.entities['inspections'][0]['chainage_start_m'],1250)
        for changes in ({'lane':None},{'direction':None},{'chainage_unit':'ft'},{'chainage':-1}):
            with self.subTest(changes=changes): self.assertTrue(self.prepare([{**good,**changes}]).errors)

    def test_missing_all_location_and_media_timestamp_mismatch_rejected(self):
        self.assertTrue(self.prepare([row(longitude=None,latitude=None,crs=None)]).errors)
        (self.path/'x.jpg').write_bytes(b'x')
        batch=self.prepare([row(evidence_path='x.jpg',media_captured_at='2025-01-01T00:01:00Z')])
        self.assertTrue(batch.errors); self.assertEqual(batch.entities['evidence'],[])

    def test_media_traversal_absolute_remote_and_symlink_escape_are_rejected(self):
        outside=self.path.parent/'outside'; outside.write_bytes(b'private')
        (self.path/'link').symlink_to(outside)
        for name in ('../outside',str(outside),'https://example.com/x.jpg','link','C:\\private\\x.jpg'):
            with self.subTest(name=name): self.assertTrue(self.prepare([row(evidence_path=name)]).errors)

    def test_duplicate_identical_skipped_conflicting_ids_quarantine_all(self):
        batch=self.prepare([row(),row()]); self.assertEqual(batch.errors,[])
        self.assertEqual(len(batch.entities['inspections']),1)
        self.assertEqual(len(self.trace(batch)['duplicates']),1)
        batch=self.prepare([row(),row(value=3)])
        self.assertEqual(len(batch.errors),2); self.assertEqual(batch.entities['inspections'],[])

    def test_yolo_candidates_never_become_physical_quantity_or_severity(self):
        batch=self.prepare([row(record_kind='detector_candidate',metric='distress_area',value=.99,unit='confidence')])
        self.assertEqual(batch.errors,[]); observation=batch.entities['observations'][0]
        self.assertEqual(observation['metric_code'],'detector_candidate')
        self.assertEqual(observation['raw_value'],.99)
        self.assertIsNone(observation['value']); self.assertIsNone(observation['unit'])
        self.assertIsNone(observation['standard_label']); self.assertIsNone(observation['severity_class'])
        self.assertEqual(observation['quality_flag'],'unverified')
        self.assertEqual(self.trace(batch)['records'][0]['raw_metric'],'distress_area')

    def test_unverified_calibration_never_valid_and_unknown_metric_rejected(self):
        for changes in ({'calibration_status':'unknown'},{'calibration_ref':''},{'quality':'unverified'}):
            with self.subTest(changes=changes):
                observation=self.prepare([row(**changes)]).entities['observations'][0]
                self.assertEqual(observation['quality_flag'],'unverified')
        self.assertTrue(self.prepare([row(metric='yolo_area',unit='m2')]).errors)

    def test_malformed_file_rows_and_invalid_configuration_fail_closed(self):
        path=self.write([row()]); path.write_text(path.read_text()+'{"broken":\n[]\n')
        batch=self.api().prepare_vehicle(path,mapping=mapping())
        self.assertEqual(len(batch.errors),2)
        for changes in ({'mapping_version':2},{'source':{'kind':'ltpp'}},{'media_tolerance_seconds':float('inf')}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.api().prepare_vehicle(path,mapping={**mapping(),**changes})

    def test_preview_confirmed_import_and_repeat_have_one_transaction_boundary(self):
        from services.mas.session_store import SessionStore
        from services.mas.approval import ApprovalService
        from services.storage import LocalStorage
        storage=LocalStorage(self.path/'business.db'); self.addCleanup(storage.close)
        repo=InfraRepository(storage.db_path); repo.migrate(); original=repo.snapshot_hash()
        batch=self.prepare([row()]); self.assertEqual(repo.snapshot_hash(),original)
        state=SessionStore(self.path/'assistant.db'); self.addCleanup(state.close)
        sid=state.create_session(); run=state.start_run(sid)
        batch=replace(batch,target_snapshot_hash=original)
        ref=state.register_record(sid,run,'import_preview',batch.to_dict(),target_hash=original)
        service=ApprovalService(state,repo,storage,self.path/'outputs')
        action=service.propose(sid,run,'import_batch',{'record_id':ref},original)
        self.assertEqual(repo.snapshot_hash(),original)
        receipt=service.resolve(sid,action.id,True); self.assertTrue(receipt.ok,receipt)
        after=repo.snapshot_hash(); self.assertEqual(service.resolve(sid,action.id,True),receipt)
        self.assertEqual(repo.snapshot_hash(),after)
        repeat=repo.apply_import(replace(batch,target_snapshot_hash=''),operation_id='second',expected_hash=after)
        self.assertEqual(repeat.inserted,0); self.assertGreater(repeat.skipped,0)

    def test_any_quarantined_row_blocks_import_of_valid_subset(self):
        repo=InfraRepository(self.path/'business.db'); repo.migrate(); before=repo.snapshot_hash()
        batch=self.prepare([row(),row(source_record_id='bad',unit='unknown')])
        with self.assertRaises(ValueError): repo.apply_import(batch,operation_id='bad',expected_hash=before)
        self.assertEqual(repo.snapshot_hash(),before)

    def test_cli_prints_simulated_replay_without_opening_database(self):
        import subprocess
        import sys
        root=Path(__file__).resolve().parents[1]
        self.assertTrue((root/'tools/replay_vehicle.py').is_file(), 'T16 replay CLI is missing')
        process=subprocess.run([sys.executable,str(root/'tools/replay_vehicle.py'),str(self.write([row()]))],
            cwd=root,text=True,capture_output=True)
        self.assertEqual(process.returncode,0,process.stderr)
        result=json.loads(process.stdout)
        self.assertEqual(result['summary']['source_kind'],'simulated')
        self.assertEqual(result['records'][0]['source_record_id'],'r1')
        self.assertEqual(list(self.path.glob('*.db')),[])

    def test_optional_text_fields_and_numeric_tolerance_are_validated_in_preview(self):
        for changes in ({'raw_label':12},{'raw_severity':3},{'calibration_ref':123},{'lane':1},{'direction':2}):
            with self.subTest(changes=changes): self.assertTrue(self.prepare([row(**changes)]).errors)
        for changes in ({'mapping_version':True},{'media_tolerance_seconds':'1'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError): self.prepare([row()],{**mapping(),**changes})

    def test_second_precision_requires_actual_clock_time_for_observation_and_media(self):
        config=mapping(); config['date']={'precision':'second','timezone':'+08:00','convention':'as_recorded'}
        (self.path/'x.jpg').write_bytes(b'x')
        for changes in ({'observed_at':'2025-01-01'},
                        {'evidence_path':'x.jpg','media_captured_at':'2025-01-01'}):
            with self.subTest(changes=changes): self.assertTrue(self.prepare([row(**changes)],config).errors)
        config['date']['format']='%Y-%m-%d'
        with self.assertRaises(ValueError): self.prepare([row(observed_at='2025-01-01')],config)

    def test_bool_numeric_duplicate_aliases_never_bypass_validation(self):
        for number,boolean in ((1,True),(0,False)):
            for values in ((number,boolean),(boolean,number)):
                with self.subTest(values=values):
                    batch=self.prepare([row(value=v) for v in values])
                    self.assertEqual(len(batch.errors),2)
                    self.assertEqual(batch.entities['inspections'],[])

    def test_replay_primary_fields_are_canonical_and_raw_values_remain_separate(self):
        emitted=[]
        path=self.write([row(record_kind='detector_candidate',metric='distress_area',value=.99,unit='m2'),
                         row(source_record_id='r2',value=100,unit='in/mile')])
        self.api().replay_vehicle(path,on_record=emitted.append,mapping=mapping())
        candidate,measurement=emitted
        self.assertEqual((candidate['metric'],candidate['value'],candidate['unit'],candidate['quality']),
                         ('detector_candidate',None,None,'unverified'))
        self.assertEqual((candidate['raw_metric'],candidate['raw_value'],candidate['raw_unit'],candidate['raw_quality']),
                         ('distress_area',.99,'m2','valid'))
        self.assertEqual(measurement['unit'],'m/km')
        self.assertAlmostEqual(measurement['value'],1.5782828282828283)
        self.assertEqual(measurement['raw_value'],100)

    def test_custom_timestamp_format_cannot_supply_escaped_or_missing_date_parts(self):
        for format_,value in (('%Y-%m-%d %%H %%M %%S','2025-01-01 %H %M %S'),
                              ('%H:%M:%S','08:00:00'),('%m-%d %H:%M:%S','01-01 08:00:00')):
            config=mapping(); config['date']={'precision':'second','timezone':'+08:00',
                'convention':'as_recorded','format':format_}
            with self.subTest(format=format_),self.assertRaises(ValueError): self.prepare([row(observed_at=value)],config)
        for format_,value in (('%Y/%m/%d %H:%M:%S','2025/01/01 08:00:00'),
                              ('%Y%m%d%H%M%S','20250101080000')):
            config=mapping(); config['date']={'precision':'second','timezone':'+08:00',
                'convention':'as_recorded','format':format_}
            batch=self.prepare([row(observed_at=value)],config)
            self.assertEqual(batch.errors,[])
            self.assertEqual(batch.entities['inspections'][0]['observed_at'],'2025-01-01T00:00:00+00:00')
