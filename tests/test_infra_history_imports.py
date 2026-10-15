"""T2 migration and historical maintenance imports, never plan approval."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from services.infra import schema
from services.infra.contracts import ImportBatch, QuerySpec
from services.infra.repository import InfraRepository


class HistoryImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'history.db'
        self.repo = InfraRepository(self.path)

    def batch(self):
        return ImportBatch({'id': 'sdr-fixture', 'kind': 'simulated'}, {
            'assets': [{'id':'r','asset_type':'road','name':'Synthetic test road'}],
            'components': [{'id':'c','asset_id':'r','component_type':'section','name':'test'}],
            'maintenance_history': [{'id':'h','candidate_id':'historical:sdr-fixture:source-1',
                'asset_id':'r','component_id':'c','source_record_id':'source-1',
                'action':'Recorded treatment test','performed_at':'2020-02-01T08:00:00+08:00',
                'currency':'unknown','status':'performed','actual_cost':None}],
        })

    def apply(self, batch=None, operation='first'):
        return self.repo.apply_import(batch or self.batch(), operation_id=operation,
                                      expected_hash=self.repo.snapshot_hash())

    def test_version_one_database_upgrades_without_changing_existing_rows(self):
        with schema.connect(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            for statement in schema._schema_statements():
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations VALUES(1,'infrastructure-core','2026-10-14T00:00:00+00:00')")
            conn.execute("INSERT INTO infra_sources(id,kind,imported_at) VALUES('original','manual','2020-01-01T00:00:00+00:00')")
            conn.execute("INSERT INTO infra_assets(id,asset_type,name,source_id) VALUES('original','bridge','Existing asset','original')")
            conn.commit()
        receipt = self.repo.migrate()
        self.assertEqual((receipt.from_version, receipt.to_version), (1, schema.VERSION))
        self.assertEqual(self.repo.query(QuerySpec('assets')).rows[0]['name'], 'Existing asset')
        with sqlite3.connect(receipt.backup_path) as conn:
            self.assertEqual(conn.execute('SELECT max(version) FROM schema_migrations').fetchone()[0], 1)
            self.assertNotIn('source_id', [r[1] for r in conn.execute('PRAGMA table_info(infra_maintenance)')])
        self.assertFalse(self.repo.migrate().changed)

    def test_version_two_validation_failure_leaves_version_one_untouched(self):
        with schema.connect(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            for statement in schema._schema_statements():
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations VALUES(1,'infrastructure-core','2026-10-14T00:00:00+00:00')")
            conn.commit()
        statements = schema._history_statements
        def invalid_migration():
            yield from statements()
            yield 'THIS IS NOT SQL'
        with patch.object(schema, '_history_statements', side_effect=invalid_migration):
            with self.assertRaises(sqlite3.OperationalError):
                self.repo.migrate()
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT max(version) FROM schema_migrations').fetchone()[0], 1)
            self.assertNotIn('source_id', [r[1] for r in conn.execute('PRAGMA table_info(infra_maintenance)')])
        self.assertEqual(self.repo.migrate().to_version, schema.VERSION)

    def test_new_database_runs_both_migrations(self):
        receipt = self.repo.migrate()
        self.assertEqual((receipt.from_version, receipt.to_version), (0, schema.VERSION))
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT version FROM schema_migrations ORDER BY version').fetchall(), [(n,) for n in range(1, schema.VERSION + 1)])

    def test_history_import_is_traceable_distinct_and_idempotent(self):
        self.repo.migrate()
        first = self.apply()
        self.assertEqual(first.inserted, 3)
        result = self.repo.query(QuerySpec('maintenance_history'))
        self.assertEqual(result.total_count, 1)
        self.assertEqual(result.source_counts, {'simulated': 1})
        event = result.rows[0]
        self.assertEqual(event['performed_at'], '2020-02-01T00:00:00+00:00')
        self.assertEqual(event['source_id'], 'sdr-fixture')
        self.assertIsNone(event['actual_cost'])
        self.assertEqual(event['status'], 'performed')
        self.assertEqual(self.apply(operation='second').inserted, 0)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_assessments').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT count(*) FROM infra_maintenance_assessments').fetchone()[0], 0)
            conn.execute("INSERT INTO infra_maintenance(id,candidate_id,asset_id,action,currency,status) VALUES('planned','proposal','r','Unapproved proposal','CNY','draft')")
        self.assertEqual(self.repo.query(QuerySpec('maintenance_history')).total_count, 1)
        self.assertEqual(self.repo.query(QuerySpec('maintenance')).total_count, 2)

    def test_history_interface_rejects_formal_approval_missing_dates_and_cost_units(self):
        self.repo.migrate()
        mutations = [dict(status='approved'), dict(performed_at=None), dict(candidate_id='formal-plan'),
                     dict(actual_cost=100, currency='unknown'), dict(actual_cost=100, currency='  '),
                     dict(actual_cost=0, currency='UNKNOWN'), dict(source_record_id='')]
        for fields in mutations:
            batch = self.batch()
            batch.entities['maintenance_history'][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.apply(batch)
            self.assertEqual(self.repo.query(QuerySpec('assets')).total_count, 0)
            self.assertEqual(self.repo.query(QuerySpec('operations')).total_count, 0)

    def test_same_source_event_key_conflict_rolls_back(self):
        self.repo.migrate()
        self.apply()
        other = self.batch()
        other.entities['maintenance_history'][0]['id'] = 'different-id'
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(other, operation='conflict')
        self.assertEqual(self.repo.query(QuerySpec('maintenance_history')).total_count, 1)

    def test_legacy_source_is_not_proof_of_performed_treatment(self):
        self.repo.migrate()
        batch = replace(self.batch(), source={'id':'sdr-fixture','kind':'legacy'})
        with self.assertRaises(ValueError):
            self.apply(batch)


if __name__ == '__main__':
    unittest.main()
