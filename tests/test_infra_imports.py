import copy
from dataclasses import replace
import hashlib
import importlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
import unittest

from services.infra.contracts import QuerySpec
from services.infra.repository import InfraRepository

FIXTURES = Path(__file__).parent / 'fixtures' / 'infra'
ROOT = Path(__file__).resolve().parents[1]


class ImportPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.mapping = json.loads((FIXTURES / 'synthetic_ltpp_mapping.json').read_text())

    def api(self):
        # A failure here explicitly identifies the missing production feature.
        self.assertTrue((ROOT / 'services/infra/imports.py').exists(),
                        'offline import preparation module must exist')
        return importlib.import_module('services.infra.imports')

    def prepare(self, path=None, mapping=None):
        return self.api().prepare_ltpp(path or FIXTURES / 'synthetic_ltpp_export.csv',
                                       mapping or self.mapping)

    def write_rows(self, rows):
        path = self.path / 'synthetic.jsonl'
        path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        return path

    def row(self, **changes):
        return dict({'RECORD': 'one', 'SECTION': 'synthetic-section',
                     'OBSERVED': '2024-01-15', 'IRI': '2.4', 'IRI_UNIT': 'm/km',
                     'DISTRESS': 'raw crack subtype', 'SEVERITY': 'low'}, **changes)

    def test_units_missing_invalid_and_original_subtypes_are_preserved(self):
        batch = self.prepare()
        self.assertEqual(batch.errors, [])
        observations = batch.entities['observations']
        self.assertEqual(len(observations), 4)
        self.assertEqual(observations[0]['value'], 2.4)
        self.assertAlmostEqual(observations[1]['value'], 100 * 25.4 / 1609.344)
        self.assertEqual(observations[1]['raw_value'], '100')
        self.assertEqual(observations[1]['raw_unit'], 'in/mile')
        self.assertIsNone(observations[2]['value'])
        self.assertEqual(observations[2]['quality_flag'], 'missing')
        self.assertIsNone(observations[3]['value'])
        self.assertEqual(observations[3]['quality_flag'], 'invalid')
        self.assertIn('bananas', observations[3]['missing_reason'])
        self.assertEqual(observations[0]['raw_label'], 'Longitudinal fatigue crack')
        self.assertIsNone(observations[0]['standard_label'])
        meta = json.loads(batch.source['units_description'])
        self.assertEqual({r['status'] for r in meta['metric_mappings']},
                         {'direct', 'converted', 'missing', 'incompatible'})
        converted = next(r for r in meta['metric_mappings'] if r['status'] == 'converted')
        self.assertIn('25.4', converted['formula'])
        self.assertTrue(converted['basis'])
        self.assertEqual(meta['maintenance_history'], 'unknown')

    def test_stable_hash_actual_input_bytes_and_explicit_synthetic_source(self):
        one, two = self.prepare(), self.prepare()
        self.assertEqual(one.to_dict(), two.to_dict())
        self.assertEqual(one.content_hash, one.computed_hash())
        self.assertTrue(one.id)
        self.assertEqual(one.target_snapshot_hash, '')
        self.assertEqual(one.source['kind'], 'simulated')
        self.assertEqual(one.source['sha256'], hashlib.sha256(
            (FIXTURES / 'synthetic_ltpp_export.csv').read_bytes()).hexdigest())
        self.assertNotIn('imported_at', one.source)

    def test_observation_date_is_not_download_or_import_date(self):
        batch = self.prepare()
        inspection = batch.entities['inspections'][0]
        self.assertEqual(inspection['observed_at'], '2024-01-15T00:00:00+00:00')
        self.assertEqual(inspection['recorded_at'], '2026-10-12T10:00:00+00:00')
        metadata = json.loads(batch.source['units_description'])
        self.assertEqual(metadata['date']['precision'], 'day')
        self.assertIn('download', metadata['recorded_at_basis'])

    def test_date_errors_report_original_row_and_missing_date(self):
        for value in ['', '2024-02-30', 'yesterday']:
            with self.subTest(value=value):
                batch = self.prepare(self.write_rows([self.row(OBSERVED=value)]))
                self.assertEqual(len(batch.errors), 1)
                self.assertEqual(batch.errors[0]['line'], 1)
                self.assertEqual(batch.errors[0]['raw_row']['OBSERVED'], value)
                self.assertIn('date', batch.errors[0]['reason'].lower())

    def test_day_dates_require_explicit_precision_timezone_and_convention(self):
        for field in ['precision', 'timezone', 'convention']:
            mapping = copy.deepcopy(self.mapping)
            del mapping['date'][field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'date|timezone|precision|convention'):
                self.prepare(mapping=mapping)
        mapping = copy.deepcopy(self.mapping)
        mapping['date'] = {'precision': 'instant'}
        batch = self.prepare(self.write_rows([self.row(OBSERVED='2024-01-15T12:00:00')]), mapping)
        self.assertTrue(batch.errors)

    def test_raw_json_integer_outside_sqlite_range_is_serializable_row_error(self):
        for value in [2**63,-(2**63)-1,10**400]:
            with self.subTest(value=value):
                original = self.row(IRI=value)
                batch = self.prepare(self.write_rows([original]))
                self.assertEqual(len(batch.errors),1)
                self.assertEqual(batch.errors[0]['line'],1)
                self.assertEqual(batch.errors[0]['raw_row']['IRI'],value)
                self.assertIn('integer',batch.errors[0]['reason'])
                self.assertEqual(batch.entities['observations'],[])
                self.assertEqual(batch.content_hash,batch.computed_hash())

    def test_numeric_parser_float_overflow_is_controlled(self):
        with self.assertRaisesRegex(ValueError,'finite'):
            self.api()._number(10**400,'physical field')

    def test_huge_numeric_text_is_preserved_as_invalid_not_an_overflow(self):
        value = '1'+'0'*400
        batch = self.prepare(self.write_rows([self.row(IRI=value)]))
        self.assertEqual(batch.errors,[])
        observation = batch.entities['observations'][0]
        self.assertEqual(observation['raw_value'],value)
        self.assertIsNone(observation['value'])
        self.assertEqual(observation['quality_flag'],'invalid')
        repo = InfraRepository(self.path/'huge-text.sqlite3')
        repo.migrate()
        repo.apply_import(batch,operation_id='huge-text',expected_hash=repo.snapshot_hash())

    def test_extreme_finite_unit_conversion_remains_finite_and_importable(self):
        batch = self.prepare(self.write_rows([self.row(IRI=1e308,IRI_UNIT='in/mile')]))
        self.assertEqual(batch.errors,[])
        self.assertLess(batch.entities['observations'][0]['value'],1e308)
        repo = InfraRepository(self.path/'finite-conversion.sqlite3')
        repo.migrate()
        repo.apply_import(batch,operation_id='finite',expected_hash=repo.snapshot_hash())

    def test_demo_seed_fits_sqlite_integer_storage(self):
        for seed in [2**63, -(2**63)-1]:
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError,'seed'):
                self.api().generate_demo(seed,3)

    def test_exact_duplicates_deduplicated_and_conflicting_keys_rejected(self):
        exact = self.prepare(self.write_rows([self.row(), self.row()]))
        self.assertEqual(exact.errors, [])
        self.assertEqual(len(exact.entities['inspections']), 1)
        self.assertEqual(json.loads(exact.source['units_description'])['duplicates'][0]['line'], 2)
        conflict = self.prepare(self.write_rows([self.row(), self.row(IRI='3.0')]))
        self.assertEqual(len(conflict.errors), 1)
        self.assertIn('conflict', conflict.errors[0]['reason'].lower())
        self.assertEqual(conflict.errors[0]['line'], 2)
        self.assertEqual(conflict.errors[0]['first_line'], 1)

    def test_csv_line_numbers_skip_blank_lines_and_preserve_multiline_start(self):
        path = self.path/'physical-lines.csv'
        path.write_text('RECORD,SECTION,OBSERVED,IRI,IRI_UNIT,DISTRESS,SEVERITY\n'
                        '\n'
                        'valid,section,2024-01-15,2.4,m/km,label,low\n'
                        '\n'
                        'bad-date,section,invalid,2.4,m/km,label,low\n'
                        '\n'
                        'multiline,section,2024-01-15,2.4,m/km,"first\nsecond",low\n'
                        '\n'
                        'bad-multiline,section,invalid,2.4,m/km,"third\nfourth",low\n')
        batch = self.prepare(path)
        self.assertEqual([e['line'] for e in batch.errors],[5,10])
        metadata = json.loads(batch.source['units_description'])
        self.assertEqual([r['line'] for r in metadata['records']],[3,7])
        self.assertEqual(batch.entities['observations'][1]['raw_label'],'first\nsecond')
        self.assertEqual(batch.errors[1]['raw_row']['DISTRESS'],'third\nfourth')

    def test_numeric_label_and_severity_are_explicit_preview_errors(self):
        for changes, expected in [({'DISTRESS':42},'raw_label'),({'SEVERITY':1},'severity_class')]:
            with self.subTest(changes=changes):
                original = self.row(**changes)
                batch = self.prepare(self.write_rows([original]))
                self.assertEqual(len(batch.errors),1)
                self.assertIn(expected,batch.errors[0]['reason'])
                self.assertEqual(batch.errors[0]['raw_row'],original)
                self.assertEqual(batch.content_hash,batch.computed_hash())
                self.assertEqual(batch.entities['observations'],[])

    def test_datetime_overflow_is_serializable_observation_error(self):
        extreme = '9999-12-31T23:59:59-23:00'
        mapping = copy.deepcopy(self.mapping)
        mapping['date'] = {'precision':'instant'}
        batch = self.prepare(self.write_rows([self.row(OBSERVED=extreme)]),mapping)
        self.assertEqual(len(batch.errors),1)
        self.assertEqual(batch.errors[0]['line'],1)
        self.assertIn('date',batch.errors[0]['reason'])
        self.assertEqual(batch.errors[0]['raw_row']['OBSERVED'],extreme)
        self.assertEqual(batch.content_hash,batch.computed_hash())

    def test_datetime_overflow_is_serializable_history_and_cli_error(self):
        extreme = '9999-12-31T23:59:59-23:00'
        mapping = copy.deepcopy(self.mapping)
        history_path = self.path/'overflow-history.jsonl'
        history_path.write_text(json.dumps({'EVENT':'one','SECTION':'synthetic-section',
                                            'DATE':extreme,'ACTION':'Crack sealing'})+'\n')
        mapping['date'] = self.mapping['date']
        mapping['history'] = {'file':str(history_path),'primary_key':['EVENT'],
                              'fields':{'asset_id':'SECTION','action':'ACTION','performed_at':'DATE'},
                              'date':{'precision':'instant'}}
        history = self.prepare(self.write_rows([self.row()]),mapping)
        self.assertEqual(len(history.errors),1)
        self.assertEqual(history.errors[0]['line'],1)
        self.assertIn('performed_at date',history.errors[0]['reason'])
        self.assertEqual(history.errors[0]['raw_row']['DATE'],extreme)
        self.assertEqual(history.content_hash,history.computed_hash())
        # CLI should report reviewable errors, not a Python traceback.
        mapping_path = self.path/'overflow-mapping.json'
        mapping_path.write_text(json.dumps(mapping))
        result = self.cli('--source','ltpp','--input',str(self.path/'synthetic.jsonl'),
                          '--mapping',str(mapping_path))
        self.assertNotEqual(result.returncode,0)
        self.assertNotIn('Traceback',result.stderr)
        self.assertEqual(len(json.loads(result.stdout)['batch']['errors']),1)

    def test_bad_csv_column_counts_return_json_serializable_row_errors(self):
        for row in ['one,section,2024-01-15,2.4,m/km,label,low,extra',
                    'one,section,2024-01-15,2.4,m/km']:
            with self.subTest(row=row):
                path = self.path/'bad-columns.csv'
                path.write_text('RECORD,SECTION,OBSERVED,IRI,IRI_UNIT,DISTRESS,SEVERITY\n'+row+'\n')
                batch = self.prepare(path)
                self.assertEqual(len(batch.errors),1)
                self.assertEqual(batch.errors[0]['line'],2)
                self.assertTrue(batch.errors[0]['raw_row'])
                self.assertEqual(batch.content_hash,batch.computed_hash())
                json.dumps(batch.to_dict(),sort_keys=True)

    def test_required_provenance_and_mapping_fields_rejected(self):
        for field in ['id', 'kind', 'dataset_version', 'uri', 'downloaded_at']:
            mapping = copy.deepcopy(self.mapping)
            del mapping['source'][field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'source|provenance'):
                self.prepare(mapping=mapping)
        mapping = copy.deepcopy(self.mapping)
        mapping['primary_key'] = []
        with self.assertRaisesRegex(ValueError, 'primary_key'):
            self.prepare(mapping=mapping)
        path = self.write_rows([self.row()])
        changed = self.row()
        del changed['RECORD']
        batch = self.prepare(self.write_rows([changed]))
        self.assertTrue(batch.errors)

    def test_original_access_release_rejected_with_export_instructions(self):
        for extension in ['mdb', 'accdb', 'zip']:
            path = self.path / ('original.' + extension)
            path.write_bytes(b'not actual public data')
            with self.subTest(extension=extension), self.assertRaisesRegex(ValueError, 'CSV|JSONL'):
                self.prepare(path)

    def test_previews_do_not_change_target_database_and_import_is_idempotent(self):
        repo = InfraRepository(self.path / 'temporary.sqlite3')
        repo.migrate()
        before = repo.snapshot_hash()
        batch = self.prepare()
        self.assertEqual(repo.snapshot_hash(), before)
        receipt = repo.apply_import(batch, operation_id='first', expected_hash=before)
        second = repo.apply_import(batch, operation_id='second', expected_hash=repo.snapshot_hash())
        self.assertGreater(receipt.inserted, 0)
        self.assertEqual(second.inserted, 0)
        self.assertEqual(second.skipped, receipt.inserted)
        mutated = self.prepare(self.write_rows([self.row()]))
        with self.assertRaisesRegex(ValueError, 'Source metadata conflict'):
            repo.apply_import(mutated, operation_id='conflict', expected_hash=repo.snapshot_hash())

    def test_legacy_creates_pending_links_only_and_keeps_original_records(self):
        path = self.path / 'legacy.sqlite3'
        with sqlite3.connect(path) as conn:
            conn.executescript('CREATE TABLE inspections(id TEXT PRIMARY KEY,max_confidence REAL);'
                               'CREATE TABLE decisions(id TEXT PRIMARY KEY);'
                               'CREATE TABLE ai_analyses(id INTEGER PRIMARY KEY);')
            conn.execute('INSERT INTO inspections VALUES (?,?)', ('legacy-image', 0.93))
            conn.execute('INSERT INTO decisions VALUES (?)', ('legacy-dispatch',))
            conn.execute('INSERT INTO ai_analyses VALUES (?)', (7,))
        class ExistingStorage:
            db_path = path
        before = path.read_bytes()
        batch = self.api().prepare_legacy(ExistingStorage())
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(batch.source['kind'], 'legacy')
        self.assertEqual(set(batch.entities), {'legacy_links'})
        self.assertEqual(len(batch.entities['legacy_links']), 3)
        self.assertTrue(all(r['entity_id'] is None for r in batch.entities['legacy_links']))
        self.assertEqual({r['legacy_id'] for r in batch.entities['legacy_links']},
                         {'legacy-image', 'legacy-dispatch', '7'})
        repo = InfraRepository(path)
        repo.migrate()
        repo.apply_import(batch, operation_id='links', expected_hash=repo.snapshot_hash())
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT max_confidence FROM inspections').fetchone()[0], 0.93)
        self.assertEqual(repo.query(QuerySpec('assets')).total_count, 0)
        self.assertEqual(repo.query(QuerySpec('observations')).total_count, 0)

    def test_legacy_new_snapshot_allows_incremental_pending_links(self):
        path = self.path / 'incremental.sqlite3'
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE inspections(id TEXT PRIMARY KEY,status TEXT)')
            conn.execute('INSERT INTO inspections VALUES (?,?)',('old','new'))
        class ExistingStorage:
            db_path = path
        api = self.api()
        first = api.prepare_legacy(ExistingStorage())
        repo = InfraRepository(path)
        repo.migrate()
        repo.apply_import(first,operation_id='legacy-first',expected_hash=repo.snapshot_hash())
        with sqlite3.connect(path) as conn:
            conn.execute('UPDATE inspections SET status=? WHERE id=?',('processed','old'))
            conn.execute('INSERT INTO inspections VALUES (?,?)',('new','new'))
        second = api.prepare_legacy(ExistingStorage())
        self.assertNotEqual(first.source['id'],second.source['id'])
        self.assertEqual(second.to_dict(),api.prepare_legacy(ExistingStorage()).to_dict())
        receipt = repo.apply_import(second,operation_id='legacy-next',expected_hash=repo.snapshot_hash())
        self.assertEqual((receipt.inserted,receipt.skipped),(1,1))
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT status FROM inspections WHERE id="old"').fetchone()[0],'processed')

    def test_mapping_is_frozen_before_read_when_caller_changes_nested_values(self):
        api = self.api()
        expected = self.prepare()
        mapping = copy.deepcopy(self.mapping)
        reached, release = threading.Event(), threading.Event()
        original = api._read
        outcomes, failures = [], []
        def synchronized_read(path):
            reached.set()
            self.assertTrue(release.wait(5))
            return original(path)
        def prepare_thread():
            try:
                outcomes.append(api.prepare_ltpp(FIXTURES/'synthetic_ltpp_export.csv',mapping))
            except BaseException as exc:
                failures.append(exc)
        with patch.object(api,'_read',synchronized_read):
            thread = threading.Thread(target=prepare_thread)
            thread.start()
            try:
                self.assertTrue(reached.wait(5))
                mapping['source']['dataset_version'] = 'changed-during-read'
                mapping['metrics'][0]['target_unit'] = 'bananas'
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures,[])
        self.assertEqual(outcomes[0].to_dict(),expected.to_dict())

    def test_demo_reproducible_three_asset_types_longitudinal_and_importable(self):
        api = self.api()
        one = api.generate_demo(20261012, 3)
        self.assertEqual(one.to_dict(), api.generate_demo(20261012, 3).to_dict())
        self.assertNotEqual(one.content_hash, api.generate_demo(20261013, 3).content_hash)
        self.assertEqual(one.source['kind'], 'simulated')
        self.assertEqual(one.errors, [])
        self.assertEqual({r['asset_type'] for r in one.entities['assets']}, {'road','bridge','tunnel'})
        inspections = one.entities['inspections']
        self.assertLess(len({r['id'] for r in inspections}), len(inspections))
        observations = one.entities['observations']
        self.assertTrue(any(r['quality_flag'] == 'missing' and r['value'] is None for r in observations))
        self.assertTrue(any(r['quality_flag'] == 'invalid' and r['value'] is None and r['raw_unit'] == 'bananas' for r in observations))
        repo = InfraRepository(self.path / 'demo.sqlite3')
        repo.migrate()
        receipt = repo.apply_import(one, operation_id='demo', expected_hash=repo.snapshot_hash())
        self.assertGreater(receipt.skipped, 0)
        for row in one.entities['assets']:
            times = {i['observed_at'] for i in inspections if i['asset_id'] == row['id']}
            self.assertGreaterEqual(len(times), 3)

    def test_demo_invalid_arguments(self):
        for seed, assets in [(True,3), (1,2), ('bad',3), (1,3.5), (1,True), (1,10001)]:
            with self.subTest(seed=seed, assets=assets), self.assertRaises(ValueError):
                self.api().generate_demo(seed, assets)

    def cli(self, *args):
        return subprocess.run([sys.executable, 'tools/prepare_infra_data.py', *args],
                              cwd=ROOT, text=True, capture_output=True)

    def test_method_configuration_rejected_before_preview_or_valid_null_version_applies(self):
        for field, value in [('method',123),('method',None),('method',''),('method_version',123)]:
            mapping = copy.deepcopy(self.mapping)
            mapping[field] = value
            with self.subTest(field=field,value=value), self.assertRaisesRegex(ValueError,field):
                self.prepare(mapping=mapping)
        mapping = copy.deepcopy(self.mapping)
        mapping['method_version'] = None
        batch = self.prepare(mapping=mapping)
        self.assertEqual(batch.errors,[])
        repo = InfraRepository(self.path/'null-method-version.sqlite3')
        repo.migrate()
        repo.apply_import(batch,operation_id='null-version',expected_hash=repo.snapshot_hash())

    def test_optional_label_and_component_name_fields_are_explicit_scalar_columns(self):
        for field in ['raw_label_field','severity_field']:
            for value in [7,'',None]:
                mapping = copy.deepcopy(self.mapping)
                mapping['metrics'][0][field] = value
                with self.subTest(field=field,value=value), self.assertRaisesRegex(ValueError,field):
                    self.prepare(mapping=mapping)
        mapping = copy.deepcopy(self.mapping)
        mapping['component'] = {'id_field':'SECTION','type':'pavement','name_field':7}
        with self.assertRaisesRegex(ValueError,'name_field'):
            self.prepare(mapping=mapping)

    def test_component_source_name_rejects_objects_without_stringifying_them(self):
        mapping = copy.deepcopy(self.mapping)
        mapping['component'] = {'id_field':'SECTION','type':'pavement','name_field':'COMPONENT_NAME'}
        for value in [{'invented':'name'},['name']]:
            with self.subTest(value=value):
                original = self.row(COMPONENT_NAME=value)
                batch = self.prepare(self.write_rows([original]),mapping)
                self.assertEqual(len(batch.errors),1)
                self.assertIn('component_name',batch.errors[0]['reason'])
                self.assertEqual(batch.errors[0]['raw_row'],original)
                self.assertEqual(batch.entities['components'],[])

    def test_recorded_date_can_replace_download_datetime_without_inventing_now(self):
        mapping = copy.deepcopy(self.mapping)
        del mapping['source']['downloaded_at']
        mapping['fields']['recorded_at'] = 'RECORDED'
        batch = self.prepare(self.write_rows([self.row(RECORDED='2024-01-16')]), mapping)
        self.assertEqual(batch.errors, [])
        self.assertEqual(batch.entities['inspections'][0]['recorded_at'], '2024-01-16T00:00:00+00:00')
        self.assertEqual(batch.to_dict(), self.prepare(self.write_rows([self.row(RECORDED='2024-01-16')]), mapping).to_dict())

    def test_explicit_quality_mapping_keeps_unaccepted_source_quality_unverified(self):
        mapping = copy.deepcopy(self.mapping)
        mapping['quality'] = {'fields': ['PROFILE_STATUS', 'VISIT_STATUS'], 'valid_values': ['E'],
                              'basis': 'Explicit synthetic test quality dictionary'}
        rows = [self.row(RECORD='accepted', PROFILE_STATUS='E', VISIT_STATUS='E'),
                self.row(RECORD='uncertain', PROFILE_STATUS='A', VISIT_STATUS='E')]
        batch = self.prepare(self.write_rows(rows), mapping)
        self.assertEqual(batch.errors, [])
        self.assertEqual([o['quality_flag'] for o in batch.entities['observations']], ['valid','unverified'])
        self.assertEqual(batch.entities['observations'][1]['value'], 2.4)
        metadata = json.loads(batch.source['units_description'])
        self.assertEqual(metadata['records'][1]['source_quality'], {'PROFILE_STATUS':'A','VISIT_STATUS':'E'})
        mapping['source']['kind'] = 'ltpp'
        del mapping['quality']
        no_quality = self.prepare(self.write_rows([self.row()]), mapping)
        self.assertEqual(no_quality.entities['observations'][0]['quality_flag'], 'unverified')

    def test_nested_measurement_is_rejected_and_invalid_numeric_retained(self):
        nested = self.prepare(self.write_rows([self.row(IRI={'invented': 2.4})]))
        self.assertTrue(nested.errors)
        for value in ['NaN', 'Infinity', '-1', 'nonnumeric']:
            with self.subTest(value=value):
                batch = self.prepare(self.write_rows([self.row(IRI=value)]))
                self.assertEqual(batch.errors, [])
                observation = batch.entities['observations'][0]
                self.assertEqual(observation['raw_value'], value)
                self.assertEqual(observation['quality_flag'], 'invalid')
                self.assertIsNone(observation['value'])

    def test_history_preview_uses_performed_events_and_retains_unknown_cost(self):
        history_path = self.path / 'synthetic-history.jsonl'
        history_path.write_text(json.dumps({'EVENT': 'event-one', 'SECTION': 'synthetic-section',
                                            'DATE': '2024-04-01', 'ACTION': 'Crack sealing'}) + '\n')
        mapping = copy.deepcopy(self.mapping)
        mapping['history'] = {'file': str(history_path), 'primary_key': ['EVENT'],
                              'fields': {'asset_id': 'SECTION', 'performed_at': 'DATE', 'action': 'ACTION'},
                              'date': mapping['date']}
        batch = self.prepare(self.write_rows([self.row()]), mapping)
        self.assertEqual(batch.errors, [])
        event = batch.entities['maintenance_history'][0]
        self.assertEqual(event['status'], 'performed')
        self.assertEqual(event['action'], 'Crack sealing')
        self.assertEqual(event['performed_at'], '2024-04-01T00:00:00+00:00')
        self.assertTrue(event['candidate_id'].startswith('historical:'))
        self.assertIsNone(event['actual_cost'])
        self.assertEqual(event['currency'], 'unknown')
        self.assertNotIn('assessment_ids', event)
        self.assertNotIn('input_hash', event)
        meta = json.loads(batch.source['units_description'])
        self.assertEqual(meta['maintenance_history'], 'events_present_coverage_unknown')
        self.assertEqual(meta['history_file']['sha256'], hashlib.sha256(history_path.read_bytes()).hexdigest())

    def test_history_cost_rejects_blank_or_case_variant_unknown_currency(self):
        mapping = copy.deepcopy(self.mapping)
        path = self.path/'currency-history.jsonl'
        mapping['history'] = {'file':str(path),'primary_key':['EVENT'],'date':mapping['date'],
                              'fields':{'asset_id':'SECTION','performed_at':'DATE','action':'ACTION',
                                        'actual_cost':'COST','currency':'CURRENCY'}}
        for currency in ['   ','\t','UNKNOWN',' Unknown ','unknown']:
            with self.subTest(currency=currency):
                original = {'EVENT':'one','SECTION':'synthetic-section','DATE':'2024-04-01',
                            'ACTION':'Crack sealing','COST':100,'CURRENCY':currency}
                path.write_text(json.dumps(original)+'\n')
                batch = self.prepare(self.write_rows([self.row()]),mapping)
                self.assertEqual(len(batch.errors),1)
                self.assertIn('currency',batch.errors[0]['reason'])
                self.assertEqual(batch.errors[0]['raw_row']['CURRENCY'],currency)
                self.assertEqual(batch.entities['maintenance_history'],[])

    def test_history_cost_without_known_currency_is_reported_before_apply(self):
        path = self.path / 'cost-history.jsonl'
        path.write_text(json.dumps({'EVENT':'e','SECTION':'synthetic-section',
                                    'DATE':'2024-04-01','ACTION':'Sealing','COST':17}) + '\n')
        mapping = copy.deepcopy(self.mapping)
        mapping['history'] = {'file':str(path),'primary_key':['EVENT'], 'date':mapping['date'],
                              'fields':{'asset_id':'SECTION','performed_at':'DATE',
                                        'action':'ACTION','actual_cost':'COST'}}
        batch = self.prepare(self.write_rows([self.row()]),mapping)
        self.assertTrue(batch.errors)
        self.assertIn('currency',batch.errors[0]['reason'])

    def test_naive_export_datetime_requires_explicit_format_timezone_and_trace(self):
        mapping = copy.deepcopy(self.mapping)
        mapping['date']['format'] = '%Y-%m-%d %H:%M:%S'
        mapping['fields']['recorded_at'] = 'LOAD_DATE'
        mapping['fields']['survey_batch_id'] = 'VISIT_NO'
        mapping['recorded_date'] = {'precision': 'second', 'timezone': '+00:00',
                                    'convention': 'as_recorded', 'format': '%Y-%m-%d %H:%M:%S'}
        mapping['preserve_fields'] = ['RUN_RECORD_STATUS']
        path = self.write_rows([self.row(OBSERVED='2024-01-15 00:00:00',
                                         LOAD_DATE='2024-02-01 12:00:00',
                                         VISIT_NO='visit-one', RUN_RECORD_STATUS='E')])
        batch = self.prepare(path, mapping)
        self.assertEqual(batch.errors, [])
        self.assertEqual(batch.entities['inspections'][0]['recorded_at'], '2024-02-01T12:00:00+00:00')
        self.assertEqual(batch.entities['inspections'][0]['survey_batch_id'], 'visit-one')
        metadata = json.loads(batch.source['units_description'])
        self.assertEqual(metadata['records'][0]['preserved'], {'RUN_RECORD_STATUS': 'E'})

    def test_cli_default_preview_never_creates_or_migrates_db(self):
        self.assertTrue((ROOT / 'tools/prepare_infra_data.py').exists(), 'preview CLI must exist')
        target = self.path / 'never-created.sqlite3'
        result = self.cli('--source','demo','--db',str(target))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(target.exists())
        self.assertEqual(json.loads(result.stdout)['mode'], 'preview')
        self.assertEqual(json.loads(result.stdout)['batch']['target_snapshot_hash'], '')
        legacy = self.path / 'unknown.sqlite3'
        with sqlite3.connect(legacy) as conn:
            conn.execute('CREATE TABLE application_data(id INTEGER)')
        before = legacy.read_bytes()
        rejected = self.cli('--source','demo','--apply','--db',str(legacy),
                            '--operation-id','op','--expected-hash','a'*64)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(legacy.read_bytes(), before)
        self.assertIn('migrat', rejected.stderr.lower())

    def test_real_sdr40_runs_history_and_raw_values_roundtrip_in_temporary_db(self):
        evidence = ROOT / 'docs/infra/evidence/ltpp-sdr40-az1024'
        mapping = json.loads((FIXTURES/'ltpp_sdr40_az1024_mapping.json').read_text())
        source_rows = [json.loads(line) for line in (evidence/'iri_per_run_joined.jsonl').read_text().splitlines()]
        batch = self.prepare(evidence/'iri_per_run_joined.jsonl',mapping)
        self.assertEqual(batch.errors,[])
        self.assertEqual(batch.source['kind'],'ltpp')
        self.assertEqual(len(batch.entities['inspections']),120)
        self.assertEqual(len({i['observed_at'] for i in batch.entities['inspections']}),24)
        self.assertEqual(len(batch.entities['maintenance_history']),8)
        self.assertEqual(len(batch.entities['observations']),480)
        repo = InfraRepository(self.path/'actual-source-temporary.sqlite3')
        repo.migrate()
        before = repo.snapshot_hash()
        receipt = repo.apply_import(batch,operation_id='actual-run',expected_hash=before)
        self.assertEqual(receipt.inserted,610)
        repeated = repo.apply_import(batch,operation_id='actual-repeat',expected_hash=repo.snapshot_hash())
        self.assertEqual((repeated.inserted,repeated.skipped),(0,610))
        stored = {r['id']:r for r in repo.query(QuerySpec('observations',limit=1000)).rows}
        inspection_keys = {i['id']:json.loads(i['source_record_id']) for i in batch.entities['inspections']}
        raw_by_key = {(r['VISIT_NO'],r['RUN_NUMBER']):r for r in source_rows}
        fields = {m['code']:m['value_field'] for m in mapping['metrics']}
        for row in batch.entities['observations']:
            actual = stored[row['id']]
            source_key = tuple(inspection_keys[row['inspection_id']])
            original_value = raw_by_key[source_key][fields[row['metric_code']]]
            self.assertEqual(actual['raw_value'],original_value)
            self.assertEqual(actual['value'],original_value)
            self.assertEqual(actual['raw_unit'],'m/km')
        history = repo.query(QuerySpec('maintenance_history',limit=100))
        self.assertEqual(history.total_count,8)
        self.assertEqual(history.source_counts,{'ltpp':8})
        self.assertTrue(all(r['actual_cost'] is None for r in history.rows))
        self.assertTrue(any(r['performed_at'].startswith('1999-04-01') for r in history.rows))
        expected_missing = sum(r[m['value_field']] is None for r in source_rows for m in mapping['metrics'])
        self.assertEqual(expected_missing,90)
        self.assertEqual(repo.query(QuerySpec('observations',filters={'quality_flag':'missing'})).total_count,expected_missing)

    def test_cli_apply_requires_explicit_arguments_and_temporary_destination(self):
        for args in [[], ['--db',str(self.path/'test.db')],
                     ['--db',str(ROOT/'forbidden-business.db'),'--operation-id','x','--expected-hash','a'*64]]:
            result = self.cli('--source','demo','--apply',*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('error', result.stderr.lower())
        repo = InfraRepository(self.path / 'temporary-apply.sqlite3')
        repo.migrate()
        result = self.cli('--source','demo','--apply','--db',str(repo.db_path),
                          '--operation-id','explicit','--expected-hash',repo.snapshot_hash())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['mode'], 'applied')
        self.assertGreater(repo.query(QuerySpec('assets')).total_count, 0)

    def test_cli_row_and_parameter_errors_exit_nonzero(self):
        for args in [['--source','demo','--assets','two'],
                     ['--source','demo','--assets','2'],
                     ['--source','ltpp','--input',str(self.write_rows([self.row(OBSERVED='')])),'--mapping',str(FIXTURES/'synthetic_ltpp_mapping.json')]]:
            result = self.cli(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr)


if __name__ == '__main__':
    unittest.main()
