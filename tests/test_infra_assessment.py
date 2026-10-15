"""T3 standards and survey-evidence gates; all databases are disposable."""
import importlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import io
import tarfile
import os
import tempfile
import unittest
from copy import deepcopy

from services.infra import schema
from services.infra.contracts import ImportBatch
from services.infra.repository import InfraRepository

FIXTURE = Path(__file__).parent / 'fixtures/infra/standard_cases.json'
STANDARD = 'JTG 5210-2018'


class StandardArithmeticTests(unittest.TestCase):
    def standard_module(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.standards'), 'verified standard rules are missing')
        return importlib.import_module('services.infra.standards')

    def test_rqi_reference_cases(self):
        module = self.standard_module()
        for case in json.loads(FIXTURE.read_text())['numeric_cases']:
            if case['metric'] != 'RQI':
                continue
            for road in (('expressway','class_i') if case['road_group']=='expressway_or_class1' else ('class_ii','class_iii','class_iv')):
                with self.subTest(case=case['id'], road=road):
                    score = module.rqi_score(float(case['iri_m_per_km']), road_class=road, pavement_type='asphalt')
                    self.assertAlmostEqual(score['raw_value'], float(case['raw_expected_decimal']), places=11)
                    self.assertEqual(score['value'], float(case['expected_2dp']))

    def test_pci_reference_cases(self):
        module = self.standard_module()
        for case in json.loads(FIXTURE.read_text())['numeric_cases']:
            if case['metric']=='PCI':
                with self.subTest(case=case['id']):
                    score = module.pci_score(float(case['weighted_damage_area_m2']),
                        surveyed_area_m2=float(case['area_m2']), pavement_type=case['surface'], road_class='class_i')
                    self.assertAlmostEqual(score['raw_value'], float(case['raw_expected_decimal']), places=11)
                    self.assertEqual(score['value'], float(case['expected_2dp']))
                    self.assertEqual(score['dr_percent'], float(case['dr_percent']))

    def test_inverse_rqi_checks(self):
        module = self.standard_module()
        for case in json.loads(FIXTURE.read_text())['inverse_rqi_checks']:
            with self.subTest(case=case):
                road = 'class_i' if case['road_group']=='expressway_or_class1' else 'class_ii'
                result = module.rqi_score(float(case['iri_inverse_decimal']), road_class=road, pavement_type='asphalt')
                self.assertAlmostEqual(result['raw_value'], float(case['rqi_exact_target']), places=11)

    def test_grade_reference_boundaries(self):
        module = self.standard_module()
        for case in json.loads(FIXTURE.read_text())['grade_cases']:
            with self.subTest(case=case):
                road = 'expressway' if case['road']=='expressway' else 'class_i'
                surface = 'concrete' if case['surface']=='concrete' else 'asphalt'
                self.assertEqual(module.classify_grade(case['metric'], case['score_to_classify'],
                    road_class=road, pavement_type=surface), case['expected_grade'])

    def test_rounding_does_not_promote_unrounded_grade(self):
        module = self.standard_module()
        # Algebraic inverse of 89.999; displayed 90.00 remains raw-grade good.
        import math
        iri = math.log((100 / 89.999 - 1) / .026) / .65
        result = module.rqi_score(iri, road_class='class_i', pavement_type='asphalt')
        self.assertEqual((result['value'], result['display_value'], result['grade']), (90.0, '90.00', '良'))
        self.assertEqual(module.pci_score(0, surveyed_area_m2=1000, pavement_type='asphalt', road_class='expressway')['display_value'], '100')

    def test_invalid_physical_inputs_rejected_and_large_iri_is_finite(self):
        module = self.standard_module()
        for value in (None, True, -1, float('nan'), float('inf'), '2'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                module.rqi_score(value, road_class='class_i', pavement_type='asphalt')
        for area in (None, 0, -1, True, float('inf')):
            with self.subTest(area=area), self.assertRaises(ValueError):
                module.pci_score(1, surveyed_area_m2=area, pavement_type='asphalt', road_class='class_i')
        self.assertEqual(module.rqi_score(1e100, road_class='class_i', pavement_type='asphalt')['value'], 0)
        for road in (None, 'US_INTERSTATE', 'class_v'):
            with self.subTest(road=road), self.assertRaises(ValueError):
                module.rqi_score(2, road_class=road, pavement_type='asphalt')

    def test_registry_is_source_versioned_and_caller_mutation_cannot_change_rules(self):
        module = self.standard_module()
        first = module.get_standard(STANDARD)
        self.assertEqual(first['document_hash'], '0aaf7e221fdd2ddb94e0b105ae0f7e161361dde21042c45220bbb0e3da3f47e4')
        self.assertEqual(first['effective_date'], '2019-05-01')
        self.assertTrue(first['source_uri'].startswith('https://xxgk.mot.gov.cn/'))
        self.assertEqual(first['verification_status'], 'official_text_verified')
        first['document_hash'] = 'changed'
        self.assertNotEqual(module.get_standard(STANDARD)['document_hash'], 'changed')
        with self.assertRaises(ValueError):
            module.get_standard('unverified-standard')


class AssessmentSchemaTests(unittest.TestCase):
    # Detect loss of explicit applicability/completeness fields, not text changes.
    def test_migration_supports_explicit_applicability_and_survey_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'new.db'
            repo = InfraRepository(path)
            repo.migrate()
            with schema.connect(path) as conn:
                component_columns = {r['name'] for r in conn.execute('PRAGMA table_info(infra_components)')}
                survey_columns = {r['name'] for r in conn.execute('PRAGMA table_info(infra_inspections)')}
            self.assertTrue({'road_class', 'pavement_type', 'applicability_json'} <= component_columns)
            self.assertIn('survey_metadata_json', survey_columns)
            self.assertGreaterEqual(schema.VERSION, 3)

    def test_consistent_assessment_read_returns_untruncated_sources_and_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = InfraRepository(Path(directory) / 'new.db')
            repo.migrate()
            repo.apply_import(ImportBatch({'id':'s','kind':'simulated'}, {
                'assets':[{'id':'r','asset_type':'road','name':'Test road'}],
                'components':[{'id':'c','asset_id':'r','component_type':'pavement','name':'Test pavement'}],
                'inspections':[{'id':'i','asset_id':'r','component_id':'c','source_record_id':'i',
                    'observed_at':'2025-01-01T00:00:00+00:00','recorded_at':'2025-01-02T00:00:00+00:00','method':'profile'}],
                'observations':[{'id':f'o{n:04}','inspection_id':'i','metric_code':'iri','value':2,'unit':'m/km'} for n in range(101)]
            }), operation_id='setup', expected_hash=repo.snapshot_hash())
            self.assertTrue(callable(getattr(repo, 'assessment_inputs', None)), 'consistent assessment reader is missing')
            before = repo.snapshot_hash()
            snapshot = repo.assessment_inputs('c', as_of='2025-02-01T00:00:00Z')
            self.assertEqual(len(snapshot['observations']), 101)
            self.assertEqual(snapshot['asset']['asset_type'], 'road')
            self.assertEqual(snapshot['sources'][0]['kind'], 'simulated')
            self.assertEqual(len(snapshot['inspections']), 1)
            self.assertEqual(snapshot['evidence'], [])
            self.assertEqual(repo.snapshot_hash(), before)


# Literal transcription for tests, independent of production registry/builders.
ASPHALT_MANUAL = [('alligator','light'),('alligator','moderate'),('alligator','severe'),
    ('block','light'),('block','severe'),('longitudinal','light'),('longitudinal','severe'),
    ('transverse','light'),('transverse','severe'),('depression','light'),('depression','severe'),
    ('rutting','light'),('rutting','severe'),('shoving','light'),('shoving','severe'),
    ('pothole','light'),('pothole','severe'),('raveling','light'),('raveling','severe'),
    ('bleeding',None),('patch',None)]
CONCRETE_MANUAL = [('shattered_slab','light'),('shattered_slab','severe'),
    ('crack','light'),('crack','moderate'),('crack','severe'),
    ('corner_break','light'),('corner_break','moderate'),('corner_break','severe'),
    ('faulting','light'),('faulting','severe'),('blow_up',None),
    ('edge_spalling','light'),('edge_spalling','moderate'),('edge_spalling','severe'),
    ('joint_seal','light'),('joint_seal','severe'),('pothole',None),('pumping',None),
    ('exposed_aggregate',None),('patch',None)]
ASPHALT_AUTO = ['alligator','block','longitudinal','transverse','depression','shoving',
    'pothole','raveling','bleeding','patch_area','patch_linear']
CONCRETE_AUTO = ['shattered_slab','crack','corner_break','faulting','blow_up','edge_spalling',
    'joint_seal','pothole','pumping','exposed_aggregate','patch_area','patch_linear']


class EvidenceAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.assessment'), 'evidence-gated assessment is missing')
        self.assess_condition = importlib.import_module('services.infra.assessment').assess_condition
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = InfraRepository(Path(self.temp.name) / 'assessment.db')
        self.repo.migrate()
        self.counter = 0

    def survey(self, *, ident='i', observed='2025-01-01T00:00:00Z', surface='asphalt',
               method='manual', area=1000, include_iri=True, include_pci=True):
        pci = {'complete':True, 'classification_verified':True, 'classification_ref':'synthetic:chapter5-reviewed',
            'measurement_ref':'synthetic:physical-survey', 'overlap_policy':'per_category_grid_counts' if method=='automated' else 'highest_weight_resolved',
            'overlap_ref':'synthetic:nonoverlapping-physical-totals', 'all_travel_lanes':True,
            'main_travel_lane':True, 'equipment_compliance_ref':'synthetic:gb26764-e61-acceptance',
            'acceptance_ref':'synthetic:survey-acceptance', 'grid_size_m':.1, 'sample_interval_m':10,
            'transverse_coverage_fraction':1.0, 'longitudinal_continuous':True,
            'crack_resolution_mm':1.0, 'recognition_accuracy':.99}
        metadata = {'scope_verified':True,'scope_ref':'synthetic:unit-scope','survey_width_m':None if area is None else area/1000,
            'iri':{'complete':True,'aggregation':'unit_mean','profile_device':True,'main_travel_lane':True,
                'valid_operating_range':True,'sample_interval_m':10,'measurement_ref':'synthetic:iri-calibration',
                'equipment_compliance_ref':'synthetic:profile-acceptance'}, 'pci':pci}
        inspection = {'id':ident,'asset_id':'r','component_id':'c','source_record_id':ident,
            'survey_batch_id':ident,'direction':'up','lane':'L1','chainage_start_m':0,
            'chainage_end_m':1000,'surveyed_length_m':1000,'surveyed_area_m2':area,
            'observed_at':observed,'recorded_at':observed,'method':method,
            'survey_metadata_json':metadata}
        observations = []
        if include_iri:
            observations.append({'id':ident+'-iri','inspection_id':ident,'metric_code':'iri',
                'value':2,'unit':'m/km','quality_flag':'valid','calibration_ref':'synthetic:profile'})
        if include_pci:
            keys = (ASPHALT_MANUAL if surface=='asphalt' else CONCRETE_MANUAL) if method=='manual' else [
                (name,None) for name in (ASPHALT_AUTO if surface=='asphalt' else CONCRETE_AUTO)]
            for n,(label,severity) in enumerate(keys):
                length_labels = ('longitudinal','transverse','rutting') if surface=='asphalt' else ('crack','faulting','edge_spalling','joint_seal','pumping')
                unit = 'grid_count' if method=='automated' else ('m' if label in length_labels else 'm2')
                observations.append({'id':f'{ident}-d{n:02}','inspection_id':ident,'metric_code':'distress_quantity',
                    'standard_label':label,'raw_label':label,'severity_class':severity,'value':0,
                    'unit':unit,'quality_flag':'valid','calibration_ref':'synthetic:physical-calibration'})
        return inspection, observations

    def load(self, surveys, *, surface='asphalt', road='class_i', kind='simulated', asset_type='road', applicability=None):
        self.counter += 1
        components = [{'id':'c','asset_id':'r','component_type':'pavement','name':'Synthetic mathematics only',
            'road_class':road,'pavement_type':surface,
            'applicability_json':{'jurisdiction':'CN','verified':True,'reference':'synthetic:explicit-road-register'} if applicability is None else applicability}]
        batch = ImportBatch({'id':'s','kind':kind}, {'assets':[{'id':'r','asset_type':asset_type,'name':'Synthetic reference road'}],
            'components':components,'inspections':[i for i,obs in surveys],
            'observations':[o for i,obs in surveys for o in obs]})
        self.repo.apply_import(batch, operation_id=f'load{self.counter}', expected_hash=self.repo.snapshot_hash())

    def assess(self, metrics=None, *, as_of='2025-12-31T00:00:00Z'):
        return self.assess_condition(self.repo, 'c', as_of=as_of, standard_id=STANDARD, metrics=metrics or ['RQI','PCI'])

    def distress(self, survey, label, severity=None):
        return next(o for o in survey[1] if o.get('standard_label')==label and o.get('severity_class')==severity)

    def test_complete_rqi_and_zero_pci_have_traceable_pure_snapshot(self):
        survey = self.survey()
        self.load([survey])
        before = self.repo.snapshot_hash()
        first, second = self.assess(), self.assess()
        self.assertEqual(first.status, 'complete')
        self.assertEqual(first.metrics['RQI']['value'], 91.29)
        self.assertEqual(first.metrics['PCI']['value'], 100)
        self.assertEqual(first.inspection_ids, ['i'])
        self.assertEqual(len(first.input_ids), 22)
        self.assertEqual(first.source_counts, {'simulated':22})
        self.assertEqual(first.applicability['jurisdiction'], 'CN')
        self.assertEqual(first.input_snapshot['standard']['document_hash'], '0aaf7e221fdd2ddb94e0b105ae0f7e161361dde21042c45220bbb0e3da3f47e4')
        self.assertEqual(first.to_dict(), second.to_dict())
        json.dumps(first.to_dict(), allow_nan=False)
        self.assertEqual(before, self.repo.snapshot_hash())
        with schema.connect(self.repo.db_path, read_only=True) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_assessments').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_standards').fetchone()[0], 0)

    def test_physical_pci_reference_examples(self):
        examples = [('asphalt','manual','longitudinal','light',50,'m',600,85),
            ('asphalt','automated','longitudinal',None,300,'grid_count',600,85),
            ('concrete','manual','crack','moderate',12.5,'m',1000,89.34),
            ('concrete','automated','crack',None,100,'grid_count',1000,89.34)]
        for n,(surface,method,label,severity,quantity,unit,area,want) in enumerate(examples):
            with self.subTest(surface=surface, method=method):
                # Isolated repository for each physical, independent reference.
                self.repo = InfraRepository(Path(self.temp.name) / f'physical{n}.db')
                self.repo.migrate()
                survey = self.survey(surface=surface, method=method, area=area)
                self.distress(survey,label,severity).update(value=quantity,unit=unit)
                self.load([survey],surface=surface)
                result = self.assess(['PCI'])
                self.assertEqual(result.status, 'complete')
                self.assertEqual(result.metrics['PCI']['value'], want)
                self.assertEqual(result.metrics['PCI']['dr_percent'], 1)

    def test_manual_and_automated_all_table_terms_have_correct_weights_and_units(self):
        # Every table weight/conversion is independently literal, not a range assertion.
        manuals = {
            'asphalt':[.6,.8,1,.6,.8,.12,.2,.12,.2,.6,1,.24,.4,.6,1,.8,1,.6,1,.2,.1],
            'concrete':[.8,1,.6,.8,1,.6,.8,1,.6,1,1,.6,.8,1,.4,.6,1,1,.3,.1]}
        autos = {'asphalt':[1,1,2,2,1,1,1,1,.2,.1,.2],
            'concrete':[1,10,1,10,1,10,6,1,10,.3,.1,.2]}
        for surface in ('asphalt','concrete'):
            for method, expected in (('manual',manuals[surface]),('automated',autos[surface])):
                self.repo = InfraRepository(Path(self.temp.name) / f'{surface}-{method}.db')
                self.repo.migrate()
                survey = self.survey(surface=surface, method=method)
                for obs in survey[1]:
                    if obs['metric_code']=='distress_quantity':
                        obs['value']=1 if method=='manual' else 100
                # Manually pre-resolved nonoverlapping physical totals.
                self.load([survey],surface=surface)
                result = self.assess(['PCI'])
                self.assertEqual(result.status, 'complete')
                terms = result.metrics['PCI']['terms']
                for term,want in zip(terms,expected):
                    with self.subTest(surface=surface,method=method,term=term['label']):
                        self.assertAlmostEqual(term['weighted_area_m2'],want,places=12)
                self.assertEqual(len(terms),len(expected))

    def test_missing_area_not_zero(self):
        self.load([self.survey(area=None)])
        result = self.assess()
        self.assertEqual(result.status, 'partial')
        self.assertEqual(result.metrics['PCI']['status'], 'insufficient_data')
        self.assertNotIn('value',result.metrics['PCI'])
        self.assertIn('PCI:surveyed_area_m2',result.missing_inputs)

    def test_zero_area_rejected(self):
        self.load([self.survey(area=0)])
        result = self.assess(['PCI'])
        self.assertEqual(result.status, 'insufficient_data')
        self.assertNotIn('value',result.metrics['PCI'])

    def test_null_missing_or_duplicate_distress_is_not_surveyed_zero(self):
        for mode in ('null','missing','duplicate'):
            with self.subTest(mode=mode):
                self.repo = InfraRepository(Path(self.temp.name) / f'{mode}.db')
                self.repo.migrate()
                survey = self.survey()
                if mode=='null': survey[1][-1]['value']=None
                if mode=='missing': survey[1].pop()
                if mode=='duplicate': survey[1].append({**survey[1][-1],'id':'duplicate'})
                self.load([survey])
                self.assertEqual(self.assess(['PCI']).status,'insufficient_data')

    def test_wrong_unit_rejected(self):
        survey = self.survey()
        survey[1][0]['unit']='in/mile'
        survey[1][1]['unit']='pixels'
        self.load([survey])
        result = self.assess()
        self.assertEqual(result.status,'insufficient_data')
        self.assertIn('RQI:unit_m/km',result.missing_inputs)
        self.assertTrue(any('unit' in x for x in result.missing_inputs if x.startswith('PCI:')))

    def test_legacy_confidence_not_measurement(self):
        survey = self.survey(method='legacy_yolo',include_pci=False)
        survey[1][0].update(metric_code='detector_confidence',value=.9,unit='ratio')
        self.load([survey],kind='legacy')
        result = self.assess()
        self.assertEqual(result.status,'insufficient_data')
        self.assertNotIn('value',result.metrics['RQI'])
        self.assertNotIn('value',result.metrics['PCI'])

    def test_unknown_chinese_class_and_applicability_remain_insufficient(self):
        self.load([self.survey()],road=None,kind='ltpp',applicability={})
        result = self.assess()
        self.assertEqual(result.status,'insufficient_data')
        self.assertIn('applicability:road_class',result.missing_inputs)
        self.assertIn('applicability:jurisdiction',result.missing_inputs)

    def test_explicit_foreign_road_and_nonroad_component_not_applicable(self):
        for n,(kind,app) in enumerate([('road',{'jurisdiction':'US','verified':True,'reference':'US test'}),('bridge',{})]):
            with self.subTest(kind=kind):
                self.repo = InfraRepository(Path(self.temp.name) / f'not-applicable{n}.db')
                self.repo.migrate()
                self.load([self.survey()],asset_type=kind,applicability=app)
                self.assertEqual(self.assess().status,'not_applicable')

    def test_latest_batch_does_not_fill_pci_from_old_complete_survey(self):
        old = self.survey(ident='old',observed='2024-01-01T00:00:00Z')
        latest = self.survey(ident='latest',include_pci=False)
        self.load([old,latest])
        result = self.assess()
        self.assertEqual(result.status,'partial')
        self.assertEqual(result.inspection_ids,['latest'])
        self.assertEqual(result.input_ids,['latest-iri'])

    def test_latest_valid_whole_survey_excludes_rejected_or_nonphysical_newer_survey(self):
        for n,invalid in enumerate(('rejected','legacy_yolo','bad_scope')):
            with self.subTest(invalid=invalid):
                self.repo=InfraRepository(Path(self.temp.name)/f'valid-whole-{n}.db')
                self.repo.migrate()
                old=self.survey(ident='old',observed='2024-01-01T00:00:00Z',include_pci=False)
                latest=self.survey(ident='latest',include_pci=False)
                if invalid=='rejected': latest[1][0]['quality_flag']='rejected'
                if invalid=='legacy_yolo': latest[0]['method']='legacy_yolo'
                if invalid=='bad_scope': latest[0]['survey_metadata_json']['scope_verified']=False
                latest[1][0]['value']=8
                self.load([old,latest])
                result=self.assess(['RQI'])
                self.assertEqual(result.status,'complete')
                self.assertEqual(result.metrics['RQI']['value'],91.29)
                self.assertEqual(result.inspection_ids,['old'])
                self.assertTrue(result.input_snapshot['excluded_inspections'])

    def test_rejected_same_batch_duplicates_and_other_lane_do_not_participate(self):
        survey=self.survey()
        survey[1].append({**survey[1][0],'id':'rejected-duplicate-iri','quality_flag':'rejected'})
        survey[1].append({**survey[1][1],'id':'rejected-duplicate-distress','quality_flag':'rejected'})
        rejected_lane=self.survey(ident='other-lane')
        rejected_lane[0]['lane']='L2'
        for observation in rejected_lane[1]: observation['quality_flag']='rejected'
        self.load([survey,rejected_lane])
        result=self.assess()
        self.assertEqual(result.status,'complete')
        self.assertEqual(result.inspection_ids,['i'])
        self.assertEqual(len(result.input_ids),22)
        excluded={row['id'] for row in result.input_snapshot['excluded_observations']}
        self.assertIn('rejected-duplicate-iri',excluded)
        self.assertIn('rejected-duplicate-distress',excluded)

    def test_different_lanes_directions_ranges_areas_and_batches_never_mix(self):
        variations = [('lane','L2'),('direction','down'),('chainage_end_m',1200),
            ('surveyed_area_m2',2000),('survey_batch_id','other')]
        for n,(field,value) in enumerate(variations):
            with self.subTest(field=field):
                self.repo = InfraRepository(Path(self.temp.name) / f'scope{n}.db')
                self.repo.migrate()
                first = self.survey(ident='first',include_pci=False)
                second = self.survey(ident='second',include_iri=False)
                second[0]['survey_batch_id']='first'
                second[0][field]=value
                if field=='chainage_end_m':
                    # Both competing ranges are valid survey units. An internally
                    # inconsistent extent is excluded by survey eligibility.
                    second[0]['surveyed_length_m']=value
                    second[0]['survey_metadata_json']['survey_width_m']=1000/value
                    second[0]['survey_metadata_json']['unit_exception_ref']='synthetic:width-change-boundary'
                if field=='surveyed_area_m2':
                    second[0]['survey_metadata_json']['survey_width_m']=value/1000
                self.load([first,second])
                result = self.assess()
                self.assertEqual(result.status,'insufficient_data')
                self.assertIn('survey:ambiguous_latest_scope',result.missing_inputs)

    def test_same_scope_can_reference_multiple_inspections_without_cross_batch_assembly(self):
        iri = self.survey(ident='iri',include_pci=False)
        distress = self.survey(ident='distress',include_iri=False)
        distress[0]['survey_batch_id']='iri'
        self.load([iri,distress])
        result = self.assess()
        self.assertEqual(result.status,'complete')
        self.assertEqual(result.inspection_ids,['distress','iri'])

    def test_future_inspection_excluded_by_as_of_and_hash(self):
        old=self.survey(ident='old')
        future=self.survey(ident='future',observed='2026-01-01T00:00:00Z')
        future[1][0]['value']=8
        self.load([old,future])
        result=self.assess()
        self.assertEqual(result.metrics['RQI']['value'],91.29)
        self.assertEqual(result.inspection_ids,['old'])
        self.assertEqual(len(result.input_snapshot['inspections']),1)

    def test_invalid_quality_no_partial_survey_or_device_acceptance_is_complete(self):
        cases = [('quality',None),('iri-complete',None),('profile-range',None),('manual-lanes',None),
            ('overlap',None),('classification',None),('scope',None),('calibration',None)]
        for n,(case,_) in enumerate(cases):
            with self.subTest(case=case):
                self.repo = InfraRepository(Path(self.temp.name) / f'gate{n}.db')
                self.repo.migrate()
                survey=self.survey()
                meta=survey[0]['survey_metadata_json']
                if case=='quality': survey[1][0]['quality_flag']='rejected'
                if case=='iri-complete': meta['iri']['complete']=False
                if case=='profile-range': meta['iri']['valid_operating_range']=False
                if case=='manual-lanes': meta['pci']['all_travel_lanes']=False
                if case=='overlap': meta['pci']['overlap_ref']=''
                if case=='classification': meta['pci']['classification_verified']=False
                if case=='scope': meta['scope_verified']=False
                if case=='calibration': survey[1][1]['calibration_ref']=None
                self.load([survey])
                result=self.assess()
                self.assertNotEqual(result.status,'complete')

    def test_automated_grid_requires_calibration_integer_counts_and_acceptance(self):
        for n,case in enumerate(('grid-size','fractional','acceptance','coverage','accuracy','rutting')):
            with self.subTest(case=case):
                self.repo=InfraRepository(Path(self.temp.name) / f'auto{n}.db')
                self.repo.migrate()
                survey=self.survey(method='automated')
                pci=survey[0]['survey_metadata_json']['pci']
                if case=='grid-size': pci['grid_size_m']=.2
                if case=='fractional': survey[1][1]['value']=.5
                if case=='acceptance': pci['equipment_compliance_ref']=''
                if case=='coverage': pci['transverse_coverage_fraction']=.69
                if case=='accuracy': pci['recognition_accuracy']=.89
                if case=='rutting': survey[1].append({**survey[1][-1],'id':'rut','standard_label':'rutting'})
                self.load([survey])
                self.assertEqual(self.assess(['PCI']).status,'insufficient_data')

    def test_pqi_mqi_are_never_faked_or_renormalized(self):
        self.load([self.survey()])
        result=self.assess(['RQI','PCI','PQI','MQI'])
        self.assertEqual(result.status,'partial')
        self.assertNotIn('value',result.metrics['PQI'])
        self.assertNotIn('value',result.metrics['MQI'])
        self.assertTrue(any('RDI' in x for x in result.missing_inputs))

    def test_input_standard_or_applicability_changes_cannot_reuse_snapshot_identity(self):
        self.load([self.survey()])
        first=self.assess()
        with schema.connect(self.repo.db_path) as conn:
            conn.execute("UPDATE infra_observations SET value=4 WHERE id='i-iri'")
        second=self.assess()
        self.assertNotEqual(first.input_hash,second.input_hash)
        self.assertNotEqual(first.id,second.id)
        with schema.connect(self.repo.db_path) as conn:
            conn.execute("UPDATE infra_components SET road_class='class_ii' WHERE id='c'")
        third=self.assess()
        self.assertNotEqual(second.id,third.id)
        self.assertEqual(first.metrics['RQI']['value'],91.29)

    def test_invalid_requests_rejected_and_before_effective_date_not_applicable(self):
        self.load([self.survey()])
        for metrics in ([],['IRI'],['RQI','RQI'],'RQI'):
            with self.subTest(metrics=metrics), self.assertRaises(ValueError):
                self.assess_condition(self.repo,'c',as_of='2025-12-31T00:00:00Z',standard_id=STANDARD,metrics=metrics)
        with self.assertRaises(ValueError): self.assess_condition(self.repo,'c',as_of='2025-01-01',standard_id=STANDARD,metrics=['RQI'])
        with self.assertRaises(ValueError): self.assess_condition(self.repo,'missing',as_of='2025-01-01T00:00:00Z',standard_id=STANDARD,metrics=['RQI'])
        self.assertEqual(self.assess(as_of='2018-01-01T00:00:00Z').status,'not_applicable')

    def test_rqi_main_travel_lane_false_or_missing_is_insufficient(self):
        for method in ('automated','profile'):
            for coverage in (False,None,True):
                with self.subTest(method=method,coverage=coverage):
                    self.repo=InfraRepository(Path(self.temp.name)/f'iri-lane-{method}-{coverage}.db')
                    self.repo.migrate()
                    survey=self.survey(method=method,include_pci=False)
                    iri=survey[0]['survey_metadata_json']['iri']
                    if coverage is None: iri.pop('main_travel_lane')
                    else: iri['main_travel_lane']=coverage
                    survey[0]['survey_metadata_json']['pci']['main_travel_lane']=False
                    self.load([survey])
                    result=self.assess(['RQI'])
                    self.assertEqual(result.status,'complete' if coverage is True else 'insufficient_data')
                    if coverage is not True:
                        self.assertIn('RQI:main_travel_lane',result.missing_inputs)
                        self.assertNotIn('value',result.metrics['RQI'])

    def test_finite_but_overflowing_distress_totals_return_explicit_insufficiency(self):
        survey=self.survey(area=1e308)
        for observation in survey[1]:
            if observation['metric_code']=='distress_quantity' and observation['unit']=='m2':
                observation['value']=1e308
        self.load([survey])
        try:
            result=self.assess(['PCI'])
        except OverflowError:
            self.fail('Finite individual quantities must not crash when the survey total overflows')
        self.assertEqual(result.status,'insufficient_data')
        self.assertNotIn('value',result.metrics['PCI'])
        json.dumps(result.to_dict(),allow_nan=False)

    def test_duplicate_iri_and_unknown_severity_are_explicitly_insufficient(self):
        survey=self.survey()
        survey[1].append({**survey[1][0],'id':'repeat-iri'})
        survey[1][1]['severity_class']='unverified_generic_crack'
        self.load([survey])
        result=self.assess()
        self.assertEqual(result.status,'insufficient_data')
        self.assertIn('RQI:ambiguous_IRI',result.missing_inputs)
        self.assertTrue(any('unsupported_category' in x for x in result.missing_inputs))

    def test_empty_survey_length_exception_and_area_scope_do_not_pass(self):
        for n,case in enumerate(('empty','short-unit','area-mismatch','negative-iri')):
            with self.subTest(case=case):
                self.repo=InfraRepository(Path(self.temp.name)/f'physical-invalid{n}.db')
                self.repo.migrate()
                survey=self.survey()
                if case=='empty': survey[1].clear()
                if case=='short-unit': survey[0].update(chainage_end_m=500,surveyed_length_m=500)
                if case=='area-mismatch': survey[0]['survey_metadata_json']['survey_width_m']=10
                if case=='negative-iri': survey[1][0]['value']=-1
                self.load([survey])
                result=self.assess()
                self.assertNotEqual(result.status,'complete')


class ExactVersionTwoMigrationTests(unittest.TestCase):
    def test_exact_committed_v2_upgrade_preserves_legacy_formal_links_and_eight_events(self):
        # The producer is exact committed 402bb54 code, not current code re-playing v2.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            old=root/'original-v2'
            old.mkdir()
            commit='402bb54d2aef6b89945adfb69b80f4a1e44db84e'
            archive=subprocess.run(['git','archive',commit,'app_config.py','services',
                'docs/infra/evidence/ltpp-sdr40-az1024','tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json'],
                cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(archive)) as package:
                package.extractall(old,filter='data')
            path=root/'exact-v2.db'
            producer = '''
import json, sys
from pathlib import Path
from services.storage import LocalStorage
from services.infra.repository import InfraRepository
from services.infra.imports import prepare_ltpp
from services.infra import schema
path=Path(sys.argv[1]); storage=LocalStorage(path)
storage.set_setting('monthly_budget',777)
storage.save_inspection({'id':'legacy-i','max_confidence':.31})
storage.save_decision({'id':'legacy-d','linked_inspection_ids':['legacy-i']})
storage.save_ai_analysis({'id':'legacy-i'},{'analysis':{'summary':'old'},'model':'test','usage':{}})
storage.close(); repo=InfraRepository(path); repo.migrate(); assert schema.VERSION==2
mapping=json.loads(Path('tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json').read_text())
batch=prepare_ltpp(Path('docs/infra/evidence/ltpp-sdr40-az1024/iri_per_run_joined.jsonl'),mapping)
repo.apply_import(batch,operation_id='exact-source',expected_hash=repo.snapshot_hash())
with schema.connect(path) as conn:
 asset=conn.execute('SELECT id FROM infra_assets ORDER BY id').fetchone()[0]
 component=conn.execute('SELECT id FROM infra_components ORDER BY id').fetchone()[0]
 observation=conn.execute('SELECT id FROM infra_observations ORDER BY id').fetchone()[0]
 conn.execute("INSERT INTO infra_standards(id,code,edition,title) VALUES('test-only','TEST-ONLY','fixture','Synthetic migration test')")
 conn.execute("INSERT INTO infra_assessments VALUES('a',?,?,'2025-01-01T00:00:00+00:00','test-only','{}','old-input','old-algorithm','partial')",(asset,component))
 conn.execute("INSERT INTO infra_assessment_inputs VALUES('a',?)",(observation,))
 conn.execute("INSERT INTO infra_forecasts VALUES('f',?,'iri','2025-01-01T00:00:00+00:00',12,'old-model','old-input','[]','[]','insufficient_data')",(component,))
 for status in ('draft','approved','performed'):
  conn.execute("INSERT INTO infra_maintenance(id,candidate_id,asset_id,component_id,action,currency,status) VALUES(?,'formal-fixture',?,?,'Synthetic old formal record','CNY',?)",('formal-'+status,asset,component,status))
 conn.execute("INSERT INTO infra_maintenance_assessments VALUES('formal-approved','a')")
 conn.execute("INSERT INTO infra_maintenance_forecasts VALUES('formal-approved','f')")
 tables=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
 before={table:{'columns':[r[1] for r in conn.execute('PRAGMA table_info('+table+')')],
  'rows':[dict(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY 1')]} for table in tables}
 assert len([r for r in before['infra_maintenance']['rows'] if r['source_id'] is not None])==8
Path(sys.argv[2]).write_text(json.dumps(before,ensure_ascii=False))
'''
            env={**os.environ,'PYTHONPATH':str(old),'PYTHONDONTWRITEBYTECODE':'1'}
            subprocess.run([sys.executable,'-c',producer,str(path),str(root/'before.json')],cwd=old,env=env,
                           capture_output=True,text=True,check=True)
            before=json.loads((root/'before.json').read_text())
            repo=InfraRepository(path)
            receipt=repo.migrate()
            self.assertEqual((receipt.from_version,receipt.to_version),(2,schema.VERSION))
            with schema.connect(path,read_only=True) as conn:
                for table,expected in before.items():
                    columns=','.join('"'+c+'"' for c in expected['columns'])
                    actual=[dict(row) for row in conn.execute(f'SELECT {columns} FROM "{table}" ORDER BY 1')]
                    if table=='schema_migrations':
                        self.assertEqual(actual[:2],expected['rows'])
                        self.assertEqual([r['version'] for r in actual],list(range(1,schema.VERSION+1)))
                    else:
                        self.assertEqual(actual,expected['rows'],table)
                self.assertEqual(conn.execute('SELECT count(*) FROM infra_maintenance WHERE source_id IS NOT NULL').fetchone()[0],8)
                self.assertTrue(all(row[0] is None and row[1] is None and row[2] is None for row in conn.execute('SELECT road_class,pavement_type,applicability_json FROM infra_components')))
                self.assertTrue(all(row[0] is None for row in conn.execute('SELECT survey_metadata_json FROM infra_inspections')))
            with schema.connect(Path(receipt.backup_path),read_only=True) as conn:
                self.assertEqual(schema.current_version(conn),2)
                self.assertNotIn('road_class',[r['name'] for r in conn.execute('PRAGMA table_info(infra_components)')])
            self.assertFalse(repo.migrate().changed)


if __name__ == '__main__':
    unittest.main()
