"""T4 temporal safety, real labels and honest offline evaluation."""
import importlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from services.infra.contracts import ImportBatch, ForecastResult, canonical_json
from services.infra.repository import InfraRepository

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / 'docs/infra/evidence/ltpp-sdr40-az1024'


def stamp(day):
    return day + 'T00:00:00+00:00'


class PredictionTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.prediction'),
                             'time-safe prediction implementation is missing')
        self.p = importlib.import_module('services.infra.prediction')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = InfraRepository(Path(self.temp.name) / 'prediction.db')
        self.repo.migrate()

    def load(self, visits, *, events=(), assets=('a',), coverage='unknown', asset_type='road', component_type='pavement', kind='simulated'):
        inspections, observations = [], []
        for n, visit in enumerate(visits):
            day, value = visit[:2]
            opts = visit[2] if len(visit) > 2 else {}
            aid = opts.get('asset', 'a')
            ident = f'i{n}'
            inspections.append({'id':ident, 'asset_id':aid, 'component_id':'c-'+aid,
                'source_record_id':ident, 'survey_batch_id':opts.get('batch', day),
                'observed_at':opts.get('observed_time',stamp(day)), 'recorded_at':stamp(opts.get('recorded', day)),
                'method':'profile', 'direction':opts.get('direction'), 'lane':opts.get('lane')})
            observations.append({'id':'o'+str(n), 'inspection_id':ident, 'metric_code':'iri',
                'value':value, 'unit':opts.get('unit','m/km'), 'quality_flag':opts.get('quality','valid')})
        history = [{'id':'m'+str(n), 'asset_id':aid, 'component_id':'c-'+aid,
            'candidate_id':'historical:s:m'+str(n), 'source_record_id':'m'+str(n),
            'action':'overlay', 'performed_at':stamp(day), 'currency':'unknown',
            'status':'performed'} for n,(day,aid) in enumerate(events)]
        batch = ImportBatch(source={'id':'s','kind':kind,'dataset_version':'test',
            'units_description':canonical_json({'maintenance_coverage':coverage})}, entities={
            'assets':[{'id':a,'asset_type':asset_type,'name':'Synthetic '+a} for a in assets],
            'components':[{'id':'c-'+a,'asset_id':a,'component_type':component_type,'name':'Synthetic'} for a in assets],
            'inspections':inspections, 'observations':observations, 'maintenance_history':history})
        self.repo.apply_import(batch, operation_id='setup', expected_hash=self.repo.snapshot_hash())

    def samples(self):
        return self.p.build_samples(self.repo, metric='iri')

    def baseline(self, kind='persistence'):
        return self.p.fit_model([], kind=kind)

    def test_future_observation_excluded(self):
        self.load([('2020-01-01',1),('2021-01-01',2),('2022-01-01',999)])
        result = self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=self.baseline())
        self.assertEqual(result.values[0]['value'],2)
        self.assertEqual(result.input_ids,['o0','o1'])
        self.assertNotIn('o2',canonical_json(result.input_snapshot))
        self.assertEqual(result.input_snapshot['features']['latest_iri'],2)

    def test_future_maintenance_excluded(self):
        self.load([('2020-01-01',1),('2021-01-01',2)],events=[('2020-07-01','a'),('2021-05-01','a')])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=self.baseline())
        self.assertEqual(result.input_snapshot['features']['past_maintenance_count'],1)
        self.assertEqual([r['id'] for r in result.input_snapshot['maintenance']],['m0'])
        self.assertIsNone(result.input_snapshot['features']['past_slope_per_year'])

    def test_target_after_training_cutoff_excluded(self):
        self.load([('2018-01-01',1),('2019-01-01',2),('2020-01-01',3),('2021-01-01',4),('2022-01-01',5)])
        split=self.p.split_samples(self.samples(),training_cutoff=stamp('2019-06-01'),validation_cutoff=stamp('2021-06-01'))
        train=split['forward_time']['train']
        self.assertEqual([r['origin_time'] for r in train],[stamp('2018-01-01')])
        self.assertTrue(all(r['target_observed_at']<=stamp('2019-06-01') for r in train))
        self.assertIn(stamp('2019-01-01'),[r['origin_time'] for r in split['forward_time']['purged']])
        model=self.p.fit_model(train,kind='persistence')
        self.assertEqual(model['training_cutoff'],stamp('2019-06-01'))

    def test_transform_fit_train_only(self):
        rows=[]
        for n in range(3):
            rows.append({'id':str(n),'asset_id':'a','component_id':'c-a','metric':'iri','horizon_months':12,
                'origin_time':stamp(f'201{n}-01-01'),'target_observed_at':stamp(f'201{n+1}-01-01'),
                'target_value':n+2.,'features':{'latest_iri':n+1.,'past_slope_per_year':None if n==0 else .5,
                    'observation_age_days':0.,'past_maintenance_count':0.}, 'maintenance_coverage':'unknown',
                'source_kind':'simulated'})
        model=self.p.fit_model(rows,kind='ridge')
        self.assertEqual(model['transform']['means'][0],2.)
        self.assertEqual(model['transform']['imputation'][1],.5)
        untouched=canonical_json(model)
        self.p.evaluate_model(model,[dict(rows[0],features={**rows[0]['features'],'latest_iri':1000000.})])
        self.assertEqual(canonical_json(model),untouched)
        self.assertNotIn('actual_horizon_days',model['features'])

    def test_group_holdout_no_overlap(self):
        visits=[(f'{year}-01-01',year-2016,{'asset':a}) for a in ('a','b','c') for year in range(2018,2025)]
        self.load(visits,assets=('a','b','c'))
        split=self.p.split_samples(self.samples(),training_cutoff=stamp('2020-06-01'),validation_cutoff=stamp('2022-06-01'),holdout_assets=['c'])
        group=split['asset_holdout']
        self.assertEqual({r['asset_id'] for r in group['test']},{'c'})
        self.assertFalse({r['asset_id'] for r in group['test']} & {r['asset_id'] for r in group['train']+group['validation']})
        self.assertNotIn('c',{r['asset_id'] for r in split['forward_time']['test']})
        self.assertEqual(split['split_id'],self.p.split_samples(self.samples(),training_cutoff=stamp('2020-06-01'),validation_cutoff=stamp('2022-06-01'),holdout_assets=['c'])['split_id'])

    def test_insufficient_history(self):
        self.load([('2020-01-01',1)])
        self.assertEqual(self.samples(),[])

        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2019-01-01'),horizon_months=12,model=self.baseline())
        self.assertEqual((result.status,result.values),('insufficient_data',[]))
        trend=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-01-01'),horizon_months=12,model=self.baseline('past_trend'))
        self.assertEqual(trend.status,'insufficient_data')
        self.assertEqual(self.p.fit_model([],kind='ridge')['status'],'insufficient_data')

    def test_intervened_horizon_excluded(self):
        self.load([('1999-03-01',1.4486),('2000-03-13',.4676)],events=[('1999-04-01','a')])
        self.assertEqual(self.samples(),[])
        report=self.p.sample_report(self.repo,metric='iri')
        self.assertEqual(len(report['intervened']),1)
        self.assertEqual(report['intervened'][0]['intervening_event_ids'],['m0'])

    def test_calendar_window_and_earlier_target_tie(self):
        self.load([('2020-01-31',1),('2020-10-30',99),('2020-12-31',2),('2021-03-03',3),('2021-05-01',99)])
        # Jan31+12 months is Jan31; Dec31 and Mar03 are 31 days away.
        row=self.samples()[0]
        self.assertEqual(row['target_observed_at'],stamp('2020-12-31'))
        self.assertEqual(row['actual_horizon_days'],335)
        self.assertNotIn('actual_horizon_days',row['features'])

    def test_calendar_bounds_not_fixed_day_approximation(self):
        self.load([('2020-05-31',1),('2021-02-27',99),('2021-02-28',2)])
        self.assertEqual(self.samples()[0]['target_value'],2)

    def test_repeat_runs_grouped_not_longitudinal_rows(self):
        self.load([('2020-01-01',1),('2020-01-01',3),('2021-01-01',2),('2021-01-01',4)])
        rows=self.samples()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['features']['latest_iri'],2)
        self.assertEqual(rows[0]['target_value'],3)
        self.assertEqual(rows[0]['origin_observation_ids'],['o0','o1'])
        self.assertIsNone(rows[0]['features']['past_slope_per_year'])

    def test_same_day_repeat_runs_with_different_times_are_one_visit(self):
        self.load([('2020-01-01',1,{'observed_time':'2020-01-01T08:00:00+00:00'}),
                   ('2020-01-01',3,{'observed_time':'2020-01-01T12:00:00+00:00'}),
                   ('2021-01-01',4,{'observed_time':'2021-01-01T12:00:00+00:00'})])
        self.assertEqual(len(self.samples()),1)
        self.assertEqual(self.samples()[0]['features']['latest_iri'],2)
        early=self.p.predict_condition(self.repo,'c-a',origin_time='2020-01-01T10:00:00+00:00',horizon_months=12,model=self.baseline())
        self.assertEqual(early.values[0]['value'],1)
        self.assertEqual(early.input_ids,['o0'])

    def test_same_day_conflicting_surveys_excluded(self):
        self.load([('2020-01-01',1,{'batch':'one'}),('2020-01-01',3,{'batch':'two'}),('2021-01-01',2)])
        self.assertEqual(self.samples(),[])
        self.assertIn('same_day_conflict',[r['reason'] for r in self.p.sample_report(self.repo,metric='iri')['rejected_observations']])

    def test_invalid_quality_and_units_never_become_labels(self):
        self.load([('2020-01-01',1),('2021-01-01',999,{'quality':'unverified'}),('2021-02-01',888,{'unit':'in/mile'})])
        self.assertEqual(self.samples(),[])

    def test_unknown_maintenance_separately_reported(self):
        self.load([('2020-01-01',1),('2021-01-01',2)])
        result=self.p.evaluate_model(self.baseline(),self.samples())
        self.assertEqual(result['coverage']['unknown']['sample_count'],1)
        self.assertEqual(result['coverage']['known_complete']['sample_count'],0)
        self.assertEqual(result['mae'],1)
        self.assertEqual(result['rmse'],1)

    def test_forward_time_purges_boundary_windows(self):
        self.load([(f'{year}-01-01',year-2017) for year in range(2018,2024)])
        split=self.p.split_samples(self.samples(),training_cutoff=stamp('2019-06-01'),validation_cutoff=stamp('2021-06-01'))['forward_time']
        self.assertTrue(all(r['origin_time']>stamp('2019-06-01') and r['target_observed_at']<=stamp('2021-06-01') for r in split['validation']))
        self.assertTrue(all(r['origin_time']>stamp('2021-06-01') for r in split['test']))
        self.assertEqual(len(split['purged']),2)

    def test_fit_rejects_unpurged_explicit_cutoff(self):
        self.load([('2018-01-01',1),('2019-01-01',2)])
        row=dict(self.samples()[0],training_cutoff=stamp('2018-06-01'))
        with self.assertRaisesRegex(ValueError,'cutoff'):
            self.p.fit_model([row],kind='ridge')

    def test_past_trend_uses_only_past_and_calendar_prediction_date(self):
        self.load([('2019-01-01',1),('2020-01-01',2),('2021-01-01',999)])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-01-01'),horizon_months=12,model=self.baseline('past_trend'))
        self.assertAlmostEqual(result.values[0]['value'],2+366/365)
        self.assertEqual(result.values[0]['predicted_at'],stamp('2021-01-01'))

    def test_past_trend_includes_age_of_latest_measurement(self):
        self.load([('2019-01-01',1),('2020-01-01',2)])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-07-01'),horizon_months=12,model=self.baseline('past_trend'))
        self.assertAlmostEqual(result.values[0]['value'],2+547/365)
        self.assertEqual(result.values[0]['predicted_at'],stamp('2021-07-01'))

    def test_model_trained_after_origin_refused(self):
        self.load([('2020-01-01',1),('2021-01-01',2)])
        model=self.p.fit_model(self.samples(),kind='persistence')
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-01-01'),horizon_months=12,model=model)
        self.assertEqual(result.status,'insufficient_data')
        self.assertIn('training_cutoff_after_origin',result.limitations)

    def test_evaluation_refuses_origins_before_model_training_cutoff(self):
        self.load([('2020-01-01',1),('2021-01-01',2)])
        rows=self.samples()
        evaluation=self.p.evaluate_model(self.p.fit_model(rows,kind='persistence'),rows)
        self.assertEqual(evaluation['status'],'insufficient_data')
        self.assertEqual(evaluation['failed'][0]['reason'],'training_cutoff_after_origin')

    def test_mixed_real_and_simulated_target_not_real_evidence(self):
        self.load([('2020-01-01',1)])
        self.repo.apply_import(ImportBatch(source={'id':'real','kind':'ltpp'},entities={
            'inspections':[{'id':'real-i','asset_id':'a','component_id':'c-a','source_record_id':'real-i',
                'survey_batch_id':'real','observed_at':stamp('2021-01-01'),'recorded_at':stamp('2021-01-01'),'method':'profile'}],
            'observations':[{'id':'real-o','inspection_id':'real-i','metric_code':'iri','value':2,'unit':'m/km','quality_flag':'valid'}]}),
            operation_id='second-source',expected_hash=self.repo.snapshot_hash())
        self.assertEqual(self.samples(),[])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=self.baseline('past_trend'))
        self.assertEqual(result.input_ids,['real-o'])
        self.assertIsNone(result.input_snapshot['features']['past_slope_per_year'])
        self.assertEqual(result.status,'insufficient_data')

    def test_mixed_source_training_and_evaluation_cohorts_refused(self):
        self.load([('2018-01-01',1),('2019-01-01',2),('2020-01-01',3)])
        rows=self.samples()
        mixed=[rows[0],dict(rows[1],source_kind='ltpp',target_source_kind='ltpp')]
        with self.assertRaisesRegex(ValueError,'source'):
            self.p.fit_model(mixed,kind='persistence')
        with self.assertRaisesRegex(ValueError,'source'):
            self.p.evaluate_model(self.baseline(),mixed)
        bad=[dict(rows[0],target_source_kind='ltpp')]
        with self.assertRaisesRegex(ValueError,'source'):
            self.p.fit_model(bad,kind='persistence')
        model=self.p.fit_model(rows,kind='persistence')
        foreign=[dict(rows[0],source_kind='ltpp',target_source_kind='ltpp',origin_time=stamp('2030-01-01'),target_observed_at=stamp('2031-01-01'))]
        with self.assertRaisesRegex(ValueError,'source'):
            self.p.evaluate_model(model,foreign)

    def test_simulated_maintenance_cannot_change_real_features_or_exclusions(self):
        self.load([('2019-01-01',1),('2020-01-01',2),('2021-01-01',3)],kind='ltpp')
        self.repo.apply_import(ImportBatch(source={'id':'sim','kind':'simulated'},entities={
            'maintenance_history':[{'id':'sim-event','asset_id':'a','component_id':'c-a','candidate_id':'historical:sim:sim-event',
                'source_record_id':'sim-event','performed_at':stamp('2019-07-01'),'action':'overlay','currency':'unknown','status':'performed'}]}),
            operation_id='sim-history',expected_hash=self.repo.snapshot_hash())
        report=self.p.sample_report(self.repo,metric='iri')
        self.assertEqual((len(report['rows']),len(report['intervened'])),(2,0))
        latest=report['rows'][1]
        self.assertEqual(latest['features']['past_maintenance_count'],0)
        self.assertIsNotNone(latest['features']['past_slope_per_year'])
        prediction=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-01-01'),horizon_months=12,model=self.baseline('past_trend'))
        self.assertEqual(prediction.input_snapshot['maintenance'],[])
        # Formal performed events without an import source remain actual evidence.
        from services.infra import schema
        with schema.connect(self.repo.db_path) as conn:
            conn.execute('INSERT INTO infra_maintenance (id,candidate_id,asset_id,component_id,action,performed_at,currency,status) VALUES(?,?,?,?,?,?,?,?)',
                ('formal-event','formal','a','c-a','overlay',stamp('2019-07-01'),'unknown','performed'))
        self.assertEqual(len(self.samples()),1)
        self.assertEqual(self.p.sample_report(self.repo,metric='iri')['intervened'][0]['intervening_event_ids'],['formal-event'])

    def test_simulated_trained_model_refused_for_real_prediction(self):
        self.load([('2019-01-01',1),('2020-01-01',2),('2021-01-01',3)],kind='ltpp')
        model=self.p.fit_model([dict(self.samples()[0],source_kind='simulated',target_source_kind='simulated')],kind='persistence')
        prediction=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=model)
        self.assertEqual(prediction.status,'insufficient_data')
        self.assertIn('source_kind_mismatch',prediction.limitations)

    def test_nonroad_and_nonpavement_iri_not_applicable(self):
        self.load([('2020-01-01',1),('2021-01-01',2)],asset_type='bridge',component_type='bridge_deck')
        self.assertEqual(self.samples(),[])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=self.baseline())
        self.assertEqual((result.status,result.values),('not_applicable',[]))
        self.assertIn('road_pavement_iri_only',result.limitations)

    def test_forecast_cannot_use_pre_intervention_latest_measurement(self):
        self.load([('2020-01-01',1)],events=[('2020-02-01','a')])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2020-03-01'),horizon_months=12,model=self.baseline())
        self.assertEqual(result.status,'insufficient_data')
        self.assertIn('no_observation_after_latest_known_maintenance',result.limitations)

    def test_selected_model_persists_split_and_validation_selection(self):
        self.load([(f'{year}-01-01',1.) for year in range(2010,2020)])
        report=self.p.evaluate_samples(self.samples(),training_cutoff=stamp('2014-06-01'),validation_cutoff=stamp('2017-06-01'))
        model=report['forward_time']['selected_model']
        self.assertEqual(model['split_definition'],report['definition'])
        self.assertEqual(model['selection']['selected_kind'],'persistence')
        self.assertEqual(model['selection']['sample_ids'],report['forward_time']['sample_ids'])
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2019-01-01'),horizon_months=12,model=model)
        self.assertEqual(result.model_metadata['selection'],model['selection'])

    def test_numerically_unusable_regression_returns_insufficient_data(self):
        self.load([(f'{year}-01-01',1e308 if year%2 else 1.) for year in range(2010,2015)])
        model=self.p.fit_model(self.samples(),kind='ridge')
        self.assertEqual(model['status'],'insufficient_data')
        canonical_json(model)

    def test_forecast_metadata_json_round_trip_and_no_business_writes(self):
        self.load([('2020-01-01',1),('2021-01-01',2)])
        before=self.repo.snapshot_hash()
        result=self.p.predict_condition(self.repo,'c-a',origin_time=stamp('2021-01-01'),horizon_months=12,model=self.p.fit_model(self.samples(),kind='persistence'))
        self.assertEqual(ForecastResult(**json.loads(canonical_json(result))).to_dict(),result.to_dict())
        self.assertEqual(result.model_metadata['training_cutoff'],stamp('2021-01-01'))
        for key in ('features','data_hash','split_id','model_version'):
            self.assertIn(key,result.model_metadata)
        self.assertEqual(result.asset_id,'a')
        self.assertEqual(self.repo.snapshot_hash(),before)

    def test_bad_horizon_and_metric_rejected(self):
        self.load([('2020-01-01',1)])
        for horizon in (True,0,24):
            with self.assertRaises(ValueError): self.p.build_samples(self.repo,metric='iri',horizon_months=horizon)
        with self.assertRaises(ValueError): self.p.build_samples(self.repo,metric='rqi')

    def test_baseline_retained_when_candidate_worse_on_validation(self):
        # No tuning/test feedback: choose on validation MAE then RMSE only.
        self.load([(f'{year}-01-01',float(min(year-2009,5))) for year in range(2010,2020)])
        report=self.p.evaluate_samples(self.samples(),training_cutoff=stamp('2014-06-01'),validation_cutoff=stamp('2017-06-01'))
        self.assertEqual(report['forward_time']['selected_kind'],'persistence')
        self.assertGreater(report['forward_time']['validation_metrics']['past_trend']['mae'],
                           report['forward_time']['validation_metrics']['persistence']['mae'])
        self.assertEqual(report['forward_time']['selection_basis'],'validation_only_mae_then_rmse')
        self.assertEqual(report['asset_holdout']['status'],'insufficient_data')

    def test_real_source_matches_independent_pairs_and_interventions(self):
        from services.infra.imports import prepare_ltpp
        batch=prepare_ltpp(REAL/'iri_per_run_joined.jsonl',json.loads((ROOT/'tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json').read_text()))
        self.assertEqual(batch.errors,[])
        self.repo.apply_import(batch,operation_id='real',expected_hash=self.repo.snapshot_hash())
        report=self.p.sample_report(self.repo,metric='iri')
        expected=[json.loads(s) for s in (REAL/'calendar_9_to_15_month_pair_examples.jsonl').read_text().splitlines()]
        actual=report['rows']+report['intervened']
        self.assertEqual(len(actual),9)
        self.assertEqual(len(report['rows']),6)
        self.assertEqual(len(report['intervened']),3)
        self.assertEqual(report['longitudinal_date_count'],24)
        for row in expected:
            match=next(r for r in actual if r['origin_time'][:10]==row['origin_observed_at'])
            self.assertEqual(match['target_observed_at'][:10],row['target_observed_at'])
            self.assertAlmostEqual(match['target_value'],row['target_mri'])
        self.assertTrue(all(r['maintenance_coverage']=='unknown' for r in actual))
        evaluation=self.p.evaluate_samples(report['rows'],training_cutoff=stamp('2000-01-01'),validation_cutoff=stamp('2014-06-30'))
        forward=evaluation['forward_time']
        self.assertEqual(forward['status'],'complete')
        self.assertEqual([forward['counts'][k]['sample_count'] for k in ('train','validation','test')],[3,2,1])
        self.assertEqual(evaluation['asset_holdout']['status'],'insufficient_data')
        self.assertTrue(math.isfinite(forward['test_metrics']['persistence']['mae']))

    def test_cli_real_manifest_and_deterministic_output(self):
        args=[sys.executable,str(ROOT/'tools/evaluate_prediction.py'),'--manifest',str(ROOT/'docs/infra/source-manifest.json')]
        one=subprocess.run(args,capture_output=True,text=True,cwd=ROOT)
        self.assertEqual(one.returncode,0,one.stderr)
        two=subprocess.run(args,capture_output=True,text=True,cwd=ROOT)
        self.assertEqual(one.stdout,two.stdout)
        report=json.loads(one.stdout)
        self.assertEqual(report['data_availability']['repeat_run_count'],120)
        self.assertEqual(report['data_availability']['original_measurement_count'],480)
        self.assertEqual(report['evaluation']['asset_holdout']['status'],'insufficient_data')
        self.assertEqual(report['provenance']['release_date_discrepancy'],json.loads((ROOT/'docs/infra/source-manifest.json').read_text())['release_date_discrepancy'])
        self.assertIn('historical real-time availability',' '.join(report['limitations']))

    def test_cli_custom_cutoff_reports_actual_cohort_counts(self):
        command=[sys.executable,str(ROOT/'tools/evaluate_prediction.py'),'--manifest',str(ROOT/'docs/infra/source-manifest.json'),
                 '--training-cutoff',stamp('2013-01-01')]
        result=subprocess.run(command,capture_output=True,text=True,cwd=ROOT)
        self.assertEqual(result.returncode,0,result.stderr)
        report=json.loads(result.stdout)
        self.assertEqual(report['evaluation']['forward_time']['counts']['train']['sample_count'],4)
        self.assertIn('4 training / 0 validation / 1 test',' '.join(report['limitations']))
        self.assertNotIn('3 training / 2 validation / 1 test',' '.join(report['limitations']))


class PredictionRepositoryTests(unittest.TestCase):
    def test_consistent_prediction_read_is_full_parameterized_and_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            repo=InfraRepository(Path(d)/'read.db'); repo.migrate()
            batch=ImportBatch(source={'id':'s','kind':'simulated'},entities={
                'assets':[{'id':'a','asset_type':'road','name':'synthetic'}],
                'components':[{'id':'c','asset_id':'a','component_type':'pavement','name':'synthetic'}],
                'inspections':[{'id':'i','asset_id':'a','component_id':'c','source_record_id':'i','method':'profile',
                    'observed_at':stamp('2020-01-01'),'recorded_at':stamp('2020-01-01')}],
                'observations':[{'id':str(n),'inspection_id':'i','metric_code':'iri','value':1,'unit':'m/km','quality_flag':'valid'} for n in range(101)]})
            repo.apply_import(batch,operation_id='setup',expected_hash=repo.snapshot_hash())
            self.assertTrue(callable(getattr(repo,'prediction_inputs',None)),'consistent prediction reader is missing')
            before=repo.snapshot_hash()
            snap=repo.prediction_inputs(metric='iri',component_id='c',as_of=stamp('2020-01-01'))
            self.assertEqual(len(snap['observations']),101)
            self.assertEqual(snap['maintenance'],[])
            self.assertEqual(repo.snapshot_hash(),before)
            with self.assertRaises(ValueError): repo.prediction_inputs(metric='iri',component_id="c' OR 1=1 --")
            with self.assertRaises(ValueError): repo.prediction_inputs(metric='iri',as_of='2020-01-01')


if __name__=='__main__': unittest.main()
