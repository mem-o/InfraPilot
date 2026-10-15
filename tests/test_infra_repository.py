"""Repository safety contracts, using temporary databases only."""
import importlib
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from services.infra.contracts import ImportBatch, QuerySpec


class InfraRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.repository'))
        self.repo_class = importlib.import_module('services.infra.repository').InfraRepository
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'infra.sqlite3'
        self.repo = self.repo_class(self.path)
        self.repo.migrate()

    def batch(self, *, source='sim', kind='simulated', suffix='', values=(None, 0, 2, 4)):
        asset = 'a' + suffix
        component = 'c' + suffix
        inspection = 'i' + suffix
        return ImportBatch(
            source={'id': source, 'kind': kind, 'seed': 17},
            entities={
                'assets': [{'id': asset, 'asset_type': 'road', 'name': '道路',
                            'geometry_json': None, 'source_id': source}],
                'components': [{'id': component, 'asset_id': asset,
                                'component_type': 'lane', 'name': '车道'}],
                'inspections': [{'id': inspection, 'asset_id': asset, 'component_id': component,
                                 'source_id': source, 'source_record_id': inspection,
                                 'observed_at': '2026-01-01T00:00:00+00:00',
                                 'recorded_at': '2026-01-02T00:00:00+00:00', 'method': 'manual'}],
                'observations': [{'id': f'o{suffix}{n}', 'inspection_id': inspection,
                                  'metric_code': 'iri', 'raw_value': v, 'raw_unit': 'm/km',
                                  'value': v, 'unit': 'm/km', 'quality_flag': 'valid'}
                                 for n, v in enumerate(values)],
            })

    def apply(self, batch, operation='op'):
        return self.repo.apply_import(batch, operation_id=operation,
                                      expected_hash=self.repo.snapshot_hash())

    def row_counts(self):
        with sqlite3.connect(self.path) as conn:
            return {t: conn.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
                    for t in ('infra_sources', 'infra_assets', 'infra_components',
                              'infra_inspections', 'infra_observations', 'infra_operations')}

    def test_constructor_does_not_create_database(self):
        untouched = Path(self.temp.name) / 'untouched.sqlite3'
        self.repo_class(untouched)
        self.assertFalse(untouched.exists())

    def test_json_contracts_preserve_null_and_zero(self):
        batch = self.batch()
        receipt = self.apply(batch)
        result = self.repo.query(QuerySpec('observations'))
        self.assertEqual(result.rows[0]['value'], None)
        self.assertEqual(result.rows[1]['value'], 0)
        self.assertEqual((receipt.inserted, receipt.updated, receipt.skipped, receipt.rejected), (7, 0, 0, 0))
        for contract in (batch, receipt, result):
            self.assertEqual(json.loads(json.dumps(contract.to_dict(), ensure_ascii=False)), contract.to_dict())

    def test_full_statistics_and_hash_ignore_preview_limit(self):
        self.apply(self.batch())
        short = self.repo.query(QuerySpec('observations', limit=1))
        long = self.repo.query(QuerySpec('observations', limit=100))
        self.assertEqual((short.total_count, short.returned_count), (4, 1))
        self.assertEqual(short.source_counts, {'simulated': 4})
        self.assertEqual(short.content_hash, long.content_hash)
        self.assertEqual(short.rows, long.rows[:1])
        zero = self.repo.query(QuerySpec('observations', limit=0))
        self.assertEqual((zero.rows, zero.total_count, zero.source_counts), ([], 4, {'simulated': 4}))
        self.assertEqual(short.content_hash, zero.content_hash)
        aggregate = self.repo.query(QuerySpec('observations', group_by=['metric_code'],
            aggregates={'n': {'function': 'count', 'field': '*'},
                        'sum_value': {'function': 'sum', 'field': 'value'},
                        'avg_value': {'function': 'avg', 'field': 'value'}}, limit=1))
        self.assertEqual(aggregate.total_count, 4)
        self.assertEqual(aggregate.rows, [{'metric_code': 'iri', 'n': 4, 'sum_value': 6.0, 'avg_value': 2.0}])
        self.assertEqual(aggregate.source_counts, {'simulated': 4})

    def test_grouped_total_count_and_sources_cover_all_rows(self):
        self.apply(self.batch())
        self.apply(self.batch(source='manual', kind='manual', suffix='2', values=(10,)), 'op2')
        result = self.repo.query(QuerySpec('observations', group_by=['quality_flag'],
            aggregates={'n': {'function': 'count', 'field': '*'}}, limit=1))
        self.assertEqual(result.total_count, 5)
        self.assertEqual(result.source_counts, {'manual': 1, 'simulated': 4})
        self.assertEqual(result.rows, [{'quality_flag': 'valid', 'n': 5}])

    def test_filters_are_bound_and_supported_operators_work(self):
        self.apply(self.batch())
        cases = [({'value': {'is_null': True}}, 1), ({'value': {'is_null': False}}, 3),
                 ({'value': {'gte': 0, 'lt': 4}}, 2), ({'value': {'in': [0, 4]}}, 2),
                 ({'value': {'in': []}}, 0), ({'value': {'ne': None}}, 3),
                 ({'value': {'eq': None}}, 1), ({'value': {'gt': 0, 'lte': 4}}, 2),
                 ({'metric_code': "iri' OR 1=1 --"}, 0)]
        for filters, expected in cases:
            with self.subTest(filters=filters):
                result = self.repo.query(QuerySpec('observations', filters=filters))
                self.assertEqual(result.total_count, expected)
        ordered = self.repo.query(QuerySpec('observations', filters={'value': {'ne': None}}, order_by=['-value'], limit=2))
        self.assertEqual([row['value'] for row in ordered.rows], [4, 2])

    def test_unknown_query_inputs_and_sql_injection_are_rejected(self):
        bad = [QuerySpec('observations; DROP TABLE infra_assets'),
               QuerySpec('observations', filters={'value OR 1=1': 0}),
               QuerySpec('observations', filters={'value': {'sql': '1=1'}}),
               QuerySpec('observations', filters={'value': {'in': '0,1'}}),
               QuerySpec('observations', filters={'value': {'is_null': 'false'}}),
               QuerySpec('observations', group_by=['1; DELETE FROM infra_sources']),
               QuerySpec('observations', aggregates={'n); DELETE': {'function': 'count', 'field': '*'}}),
               QuerySpec('observations', aggregates={'n': {'function': 'total', 'field': 'value'}}),
               QuerySpec('observations', aggregates={'n': {'function': 'count', 'field': '*', 'sql': '1'}}),
               QuerySpec('observations', aggregates={'n': {'function': 'sum', 'field': '*'}}),
               QuerySpec('observations', order_by=['value DESC; DROP TABLE infra_sources']),
               QuerySpec('observations', limit=-1), QuerySpec('observations', limit=10001),
               QuerySpec('observations', limit=True), QuerySpec('observations', limit=1.5),
               QuerySpec('observations', group_by=('metric_code',)),
               QuerySpec('observations', order_by=('metric_code',)),
               QuerySpec('observations', filters={1: 'invalid'}),
               {'entity': 'observations', 'sql': 'SELECT 1'}, {'entity': 'observations', 'offset': 1}]
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.repo.query(spec)
        self.assertEqual(self.repo.query({'entity': 'assets', 'limit': 1}).total_count, 0)

    def test_duplicate_import_and_restart_return_original_receipt(self):
        batch = self.batch()
        before = self.repo.snapshot_hash()
        receipt = self.repo.apply_import(batch, operation_id='once', expected_hash=before)
        after = self.repo.snapshot_hash()
        recovered = self.repo_class(self.path).apply_import(batch, operation_id='once', expected_hash=before)
        self.assertEqual(recovered, receipt)
        self.assertEqual(self.repo.snapshot_hash(), after)
        second = self.apply(batch, 'twice')
        self.assertEqual((second.inserted, second.skipped), (0, 7))
        self.assertEqual(self.repo.snapshot_hash(), after)
        self.assertEqual(self.row_counts()['infra_operations'], 2)

    def test_operation_id_conflict_rejects_changed_payload(self):
        self.apply(self.batch())
        before = self.row_counts()
        with self.assertRaisesRegex(ValueError, 'operation'):
            self.apply(self.batch(suffix='other'), 'op')
        self.assertEqual(self.row_counts(), before)

    def test_stale_snapshot_and_bad_batch_hash_reject_without_writes(self):
        old = self.repo.snapshot_hash()
        self.apply(self.batch())
        before = self.row_counts()
        for batch, expected in [(self.batch(suffix='x'), old),
                                (replace(self.batch(suffix='x'), content_hash='incorrect'), self.repo.snapshot_hash()),
                                (replace(self.batch(suffix='x'), target_snapshot_hash='different'), self.repo.snapshot_hash())]:
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                self.repo.apply_import(batch, operation_id='reject', expected_hash=expected)
            self.assertEqual(self.row_counts(), before)
        valid = self.batch(suffix='x')
        valid = replace(valid, content_hash=valid.computed_hash(), target_snapshot_hash=self.repo.snapshot_hash())
        self.assertEqual(self.apply(valid, 'good').inserted, 7)

    def test_source_conflict_unknown_fields_and_preparation_errors_reject(self):
        self.apply(self.batch())
        before = self.row_counts()
        bad = [replace(self.batch(suffix='x'), source={'id': 'sim', 'kind': 'simulated', 'seed': 18}),
               replace(self.batch(suffix='x'), source={'id': 'other'}),
               replace(self.batch(suffix='x'), source={'id': 'other', 'kind': 'unverified'}),
               replace(self.batch(suffix='x'), source={'id': 'other', 'kind': 'manual', 'unknown': 1}),
               replace(self.batch(suffix='x'), errors=[{'row': 2, 'reason': 'missing date'}]),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'assets': [{'id': 'x', 'unknown': 1}]}),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'assets': [{'id': 'x', 'asset_type': 'road', 'name': 'x', 'source_id': 'sim'}]}),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'assessments': []}),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'forecasts': []}),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'maintenance': []}),
               ImportBatch({'id': 'new', 'kind': 'manual'}, {'standards': []})]
        for batch in bad:
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                self.apply(batch, 'bad')
            self.assertEqual(self.row_counts(), before)

    def test_constraint_failure_rolls_back_source_and_all_prior_entities(self):
        batch = self.batch()
        batch.entities['observations'].append({'id': 'bad', 'inspection_id': 'missing', 'metric_code': 'iri'})
        before = self.row_counts()
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(batch)
        self.assertEqual(self.row_counts(), before)
        self.assertEqual(self.repo_class(self.path).snapshot_hash(), self.repo.snapshot_hash())

    def test_source_unique_key_conflict_and_existing_record_conflict_reject(self):
        self.apply(self.batch())
        before = self.row_counts()
        batch = ImportBatch({'id': 'sim', 'kind': 'simulated', 'seed': 17}, {'inspections': [
            {'id': 'different', 'asset_id': 'a', 'source_record_id': 'i', 'source_id': 'sim',
             'observed_at': '2026-01-01T00:00:00Z', 'recorded_at': '2026-01-02T00:00:00Z', 'method': 'manual'}]})
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(batch, 'duplicate-source-key')
        conflicting = self.batch()
        conflicting.entities['assets'][0]['name'] = '改名'
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.apply(conflicting, 'changed')
        self.assertEqual(self.row_counts(), before)

    def test_cross_asset_inspection_rejected_in_transaction(self):
        self.apply(self.batch())
        batch = ImportBatch({'id': 'manual', 'kind': 'manual'}, {
            'assets': [{'id': 'a2', 'asset_type': 'bridge', 'name': '桥'}],
            'inspections': [{'id': 'wrong', 'asset_id': 'a2', 'component_id': 'c', 'source_record_id': 'wrong', 'observed_at': '2026-01-01T00:00:00Z',
                             'recorded_at': '2026-01-02T00:00:00Z', 'method': 'manual'}]})
        before = self.row_counts()
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(batch, 'cross-asset')
        self.assertEqual(self.row_counts(), before)

    def test_legacy_link_can_remain_unassociated_without_asset_fabrication(self):
        batch = ImportBatch({'id': 'legacy', 'kind': 'legacy'}, {'legacy_links': [
            {'legacy_table': 'inspections', 'legacy_id': 'old', 'entity_type': 'inspection', 'entity_id': None}]})
        receipt = self.apply(batch)
        self.assertEqual(receipt.inserted, 1)
        result = self.repo.query(QuerySpec('legacy_links'))
        self.assertIsNone(result.rows[0]['entity_id'])
        self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 0)
        self.assertEqual(self.apply(batch, 'second').skipped, 1)

    def test_import_rejects_naive_dates_and_foreign_source_observations(self):
        for timestamp in ('2026-01-01', '2026-01-01T00:00:00', 'not-a-date'):
            batch = self.batch()
            batch.entities['inspections'][0]['observed_at'] = timestamp
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                self.apply(batch)
        self.apply(self.batch())
        before = self.row_counts()
        batch = ImportBatch({'id': 'foreign', 'kind': 'manual'}, {'observations': [
            {'id': 'foreign', 'inspection_id': 'i', 'metric_code': 'iri', 'value': 1, 'unit': 'm/km'}]})
        with self.assertRaisesRegex(ValueError, 'source'):
            self.apply(batch, 'foreign')
        self.assertEqual(self.row_counts(), before)

    def test_numeric_aggregates_reject_text_fields(self):
        self.apply(self.batch())
        for function in ('sum', 'avg'):
            with self.subTest(function=function), self.assertRaises(ValueError):
                self.repo.query(QuerySpec('observations', aggregates={
                    'result': {'function': function, 'field': 'metric_code'}}))
        result = self.repo.query(QuerySpec('observations', aggregates={
            'first': {'function': 'min', 'field': 'metric_code'},
            'last': {'function': 'max', 'field': 'metric_code'}}))
        self.assertEqual(result.rows, [{'first': 'iri', 'last': 'iri'}])

    def test_derived_records_do_not_claim_asset_source_as_input_source(self):
        self.apply(self.batch(source='manual', kind='manual'))
        batch = ImportBatch({'id': 'sim', 'kind': 'simulated'}, {
            'inspections': [{'id': 'is', 'asset_id': 'a', 'component_id': 'c',
                             'source_record_id': 'is', 'observed_at': '2026-01-01T00:00:00Z',
                             'recorded_at': '2026-01-02T00:00:00Z', 'method': 'simulation'}],
            'observations': [{'id': 'os', 'inspection_id': 'is', 'metric_code': 'iri', 'value': 2, 'unit': 'm/km'}]})
        self.apply(batch, 'sim')
        with sqlite3.connect(self.path) as conn:
            conn.execute("INSERT INTO infra_standards(id,code,edition,title) VALUES('std','test','1','test')")
            conn.execute("INSERT INTO infra_assessments(id,asset_id,component_id,as_of,standard_id,result_json,input_hash,algorithm_version,status) VALUES('assess','a','c','2026-01-01T00:00:00Z','std','{}','h','test','complete')")
            conn.execute("INSERT INTO infra_assessment_inputs VALUES('assess','os')")
            conn.execute("INSERT INTO infra_forecasts(id,component_id,metric_code,origin_time,horizon_months,model_version,input_hash,values_json,limitations_json,status) VALUES('f','c','iri','2026-01-01T00:00:00Z',12,'test','h','[]','[]','complete')")
            conn.execute("INSERT INTO infra_maintenance(id,candidate_id,asset_id,component_id,action,currency,status) VALUES('m','candidate','a','c','test','CNY','planned')")
            conn.execute("INSERT INTO infra_maintenance_assessments VALUES('m','assess')")
            conn.execute("INSERT INTO infra_maintenance_forecasts VALUES('m','f')")
        self.assertEqual(self.repo.query(QuerySpec('assessment_inputs')).source_counts, {'simulated': 1})
        for entity in ('assessments', 'forecasts', 'maintenance', 'maintenance_assessments', 'maintenance_forecasts'):
            with self.subTest(entity=entity):
                self.assertEqual(self.repo.query(QuerySpec(entity)).source_counts, {'unattributed': 1})
        legacy = ImportBatch({'id': 'legacy', 'kind': 'legacy'}, {'legacy_links': [
            {'legacy_table': 'inspections', 'legacy_id': 'old', 'entity_type': 'inspection'}]})
        self.apply(legacy, 'legacy')
        self.assertEqual(self.repo.query(QuerySpec('legacy_links')).source_counts, {'legacy': 1})

    def test_bad_source_kind_type_is_rejected_as_invalid_input(self):
        with self.assertRaises(ValueError):
            self.apply(ImportBatch({'id': 'x', 'kind': ['manual']}, {}))

    def test_receipt_failure_rolls_back_and_can_be_retried(self):
        batch = self.batch()
        before = self.row_counts()
        with sqlite3.connect(self.path) as conn:
            conn.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON infra_operations BEGIN SELECT RAISE(ABORT,'injected receipt failure'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'injected receipt failure'):
            self.apply(batch)
        self.assertEqual(self.row_counts(), before)
        with sqlite3.connect(self.path) as conn:
            conn.execute('DROP TRIGGER reject_receipt')
        self.assertEqual(self.apply(batch).inserted, 7)

    def test_applied_payload_is_the_same_snapshot_that_was_hashed(self):
        batch = self.batch()
        batch = replace(batch, content_hash=batch.computed_hash())
        expected = self.repo.snapshot_hash()
        read_state = self.repo._snapshot_hash
        def mutate_external_batch(conn):
            state = read_state(conn)
            batch.entities['assets'][0]['name'] = '并发修改'
            return state
        with patch.object(self.repo, '_snapshot_hash', side_effect=mutate_external_batch):
            self.repo.apply_import(batch, operation_id='snapshot', expected_hash=expected)
        self.assertEqual(self.repo.query(QuerySpec('assets')).rows[0]['name'], '道路')

    def test_import_hash_metadata_types_and_non_json_values_rejected(self):
        for batch in (replace(self.batch(), content_hash=0),
                      replace(self.batch(), target_snapshot_hash=[]),
                      ImportBatch({'id': 'x', 'kind': 'manual', 'seed': object()}, {})):
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                self.apply(batch)
        self.assertEqual(self.row_counts()['infra_sources'], 0)

    def test_concurrent_writers_recheck_hash_after_obtaining_write_lock(self):
        expected = self.repo.snapshot_hash()
        barrier = Barrier(2)
        def apply(index):
            repository = self.repo_class(self.path)
            barrier.wait(timeout=5)
            try:
                return repository.apply_import(self.batch(source=f's{index}', suffix=str(index)),
                                               operation_id=f'op{index}', expected_hash=expected)
            except ValueError as error:
                return str(error)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(apply, (1, 2)))
        receipts = [result for result in results if not isinstance(result, str)]
        failures = [result for result in results if isinstance(result, str)]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(len(failures), 1)
        self.assertIn('Stale', failures[0])
        self.assertEqual(self.row_counts()['infra_operations'], 1)
        self.assertEqual(self.row_counts()['infra_assets'], 1)

    def test_grouped_preview_hash_and_counts_cover_hidden_groups(self):
        batch = self.batch()
        batch.entities['observations'][-1]['metric_code'] = 'rqi'
        self.apply(batch)
        spec = QuerySpec('observations', group_by=['metric_code'],
                         aggregates={'n': {'function': 'count', 'field': '*'}})
        short = self.repo.query(replace(spec, limit=1))
        full = self.repo.query(spec)
        self.assertEqual(short.rows, [{'metric_code': 'iri', 'n': 3}])
        self.assertEqual(full.rows, [{'metric_code': 'iri', 'n': 3}, {'metric_code': 'rqi', 'n': 1}])
        self.assertEqual((short.total_count, short.source_counts), (4, {'simulated': 4}))
        self.assertEqual(short.content_hash, full.content_hash)

    def test_dates_normalize_to_utc_for_equivalent_time_filters_and_order(self):
        batch = self.batch()
        batch.entities['inspections'][0]['observed_at'] = '2026-01-01T08:00:00+08:00'
        self.apply(batch)
        other = ImportBatch({'id': 'sim', 'kind': 'simulated', 'seed': 17}, {'inspections': [
            {'id': 'i2', 'asset_id': 'a', 'component_id': 'c', 'source_record_id': 'i2',
             'observed_at': '2026-01-01T01:00:00Z', 'recorded_at': '2026-01-02T08:00:00+08:00', 'method': 'manual'},
            {'id': 'i3', 'asset_id': 'a', 'component_id': 'c', 'source_record_id': 'i3',
             'observed_at': '2025-12-31T19:00:00-05:00', 'recorded_at': '2026-01-02T00:00:00Z', 'method': 'manual'}]})
        self.apply(other, 'times')
        rows = self.repo.query(QuerySpec('inspections', order_by=['observed_at'])).rows
        self.assertEqual([row['id'] for row in rows], ['i', 'i3', 'i2'])
        self.assertEqual(rows[0]['observed_at'], '2026-01-01T00:00:00+00:00')
        self.assertEqual(rows[1]['observed_at'], rows[0]['observed_at'])
        self.assertEqual(rows[2]['recorded_at'], '2026-01-02T00:00:00+00:00')
        filters = [({'observed_at': '2026-01-01T08:00:00+08:00'}, 2),
                   ({'observed_at': {'eq': '2025-12-31T19:00:00-05:00'}}, 2),
                   ({'observed_at': {'gt': '2026-01-01T00:00:00Z'}}, 1),
                   ({'observed_at': {'gte': '2026-01-01T08:00:00+08:00', 'lt': '2026-01-01T09:00:00+08:00'}}, 2),
                   ({'observed_at': {'in': ['2026-01-01T08:00:00+08:00', '2025-12-31T20:00:00-05:00']}}, 3)]
        for conditions, count in filters:
            with self.subTest(conditions=conditions):
                self.assertEqual(self.repo.query(QuerySpec('inspections', filters=conditions)).total_count, count)
        for condition in ('2026-01-01', {'gt': '2026-01-01T00:00:00'}, {'in': ['2026-01-01']}):
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                self.repo.query(QuerySpec('inspections', filters={'observed_at': condition}))

    def test_aggregate_alias_case_collisions_are_rejected(self):
        self.apply(self.batch(values=(2, 4)))
        specs = [QuerySpec('observations', group_by=['metric_code'], aggregates={
                    'METRIC_CODE': {'function': 'count', 'field': '*'}}),
                 QuerySpec('observations', aggregates={
                    'n': {'function': 'count', 'field': '*'},
                    'N': {'function': 'sum', 'field': 'value'}})]
        for spec in specs:
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, 'alias'):
                self.repo.query(spec)

    def test_aggregate_overflow_is_rejected_instead_of_returning_infinity(self):
        self.apply(self.batch(values=(1e308, 1e308)))
        for function in ('sum', 'avg'):
            with self.subTest(function=function), self.assertRaisesRegex(ValueError, 'finite'):
                self.repo.query(QuerySpec('observations', aggregates={
                    'result': {'function': function, 'field': 'value'}}))

    def test_query_detaches_nested_parameters_before_database_reads(self):
        self.apply(self.batch())
        original = QuerySpec('observations', filters={'value': {'gte': 0}},
                             group_by=['metric_code'],
                             aggregates={'n': {'function': 'count', 'field': '*'}},
                             order_by=['metric_code'])
        expected = self.repo.query(original)
        source_counts = self.repo._source_counts
        def mutate_caller(*args, **kwargs):
            original.filters['value']['gte'] = 4
            original.group_by[:] = ['quality_flag']
            original.aggregates['n']['function'] = 'sum'
            original.aggregates['n']['field'] = 'value'
            original.order_by[:] = ['-quality_flag']
            return source_counts(*args, **kwargs)
        with patch.object(self.repo, '_source_counts', side_effect=mutate_caller):
            actual = self.repo.query(original)
        self.assertEqual(actual.filters, expected.filters)
        self.assertEqual(actual.rows, expected.rows)
        self.assertEqual(actual.total_count, expected.total_count)
        self.assertEqual(actual.content_hash, expected.content_hash)
        self.assertNotEqual(original.filters, actual.filters)

    def test_hash_tracks_nonpreview_and_legacy_changes(self):
        self.apply(self.batch())
        first = self.repo.query(QuerySpec('observations', limit=1))
        state = self.repo.snapshot_hash()
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE infra_observations SET value=9 WHERE id='o3'")
        second = self.repo.query(QuerySpec('observations', limit=1))
        self.assertEqual(first.rows, second.rows)
        self.assertNotEqual(first.content_hash, second.content_hash)
        self.assertNotEqual(state, self.repo.snapshot_hash())
        with sqlite3.connect(self.path) as conn:
            conn.execute('CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)')
            conn.execute("INSERT INTO settings VALUES ('monthly_budget','100')")
        state = self.repo.snapshot_hash()
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE settings SET value='200'")
        self.assertNotEqual(state, self.repo.snapshot_hash())


if __name__ == '__main__':
    unittest.main()
