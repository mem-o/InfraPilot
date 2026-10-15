import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.storage import LocalStorage
from services.infra import schema


class InfraSchemaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'business.db'
        self.storage = LocalStorage(self.path)
        self.addCleanup(self.storage.close)
        self.storage.set_setting('monthly_budget', 777)
        self.storage.save_inspection({'id': 'old-inspection', 'max_confidence': .31})
        self.storage.save_decision({'id': 'old-decision', 'linked_inspection_ids': ['old-inspection']})
        self.storage.save_ai_analysis({'id': 'old-inspection'}, {'analysis': {'summary': '历史'}, 'model': 'test', 'usage': {}})

    def legacy_rows(self, path=None):
        with sqlite3.connect(path or self.path) as conn:
            return {t: conn.execute(f'SELECT * FROM {t} ORDER BY 1').fetchall()
                    for t in ('settings', 'inspections', 'decisions', 'ai_analyses')}

    def test_upgrade_preserves_legacy(self):
        before = self.legacy_rows()
        receipt = schema.migrate(self.path)
        self.assertEqual(self.legacy_rows(), before)
        self.assertEqual((receipt.from_version, receipt.to_version, receipt.changed), (0, schema.VERSION, True))
        self.assertEqual(self.legacy_rows(Path(receipt.backup_path)), before)
        self.assertEqual(self.storage.get_setting('monthly_budget'), '777')
        self.assertEqual(self.storage.list_ai_analyses()[0]['id'], 1)

    def test_migration_is_idempotent(self):
        schema.migrate(self.path)
        with schema.connect(self.path) as conn:
            before = conn.execute('SELECT name, sql FROM sqlite_master ORDER BY name').fetchall()
        second = schema.migrate(self.path)
        with schema.connect(self.path) as conn:
            after = conn.execute('SELECT name, sql FROM sqlite_master ORDER BY name').fetchall()
            self.assertEqual(conn.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], schema.VERSION)
        self.assertEqual([tuple(r) for r in before], [tuple(r) for r in after])
        self.assertFalse(second.changed)
        self.assertIsNone(second.backup_path)

    def test_validation_failure_keeps_original_untouched(self):
        before = self.legacy_rows()
        with patch.object(schema, '_apply_schema', side_effect=RuntimeError('injected DDL failure')):
            with self.assertRaisesRegex(RuntimeError, 'injected'):
                schema.migrate(self.path)
        self.assertEqual(self.legacy_rows(), before)
        with sqlite3.connect(self.path) as conn:
            self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name='schema_migrations'").fetchone())

    def test_live_failure_rolls_back_all_ddl(self):
        apply = schema._apply_schema
        calls = []
        def fail_live(conn):
            calls.append(1)
            apply(conn)
            if len(calls) == 2:
                raise RuntimeError('live failure')
        before = self.legacy_rows()
        with patch.object(schema, '_apply_schema', side_effect=fail_live):
            with self.assertRaisesRegex(RuntimeError, 'live failure'):
                schema.migrate(self.path)
        self.assertEqual(self.legacy_rows(), before)
        with sqlite3.connect(self.path) as conn:
            self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'infra_%'").fetchall())

    def test_online_backup_includes_committed_wal_and_restore(self):
        with sqlite3.connect(self.path) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO settings VALUES ('wal-only','present')")
            writer.commit()
            receipt = schema.migrate(self.path)
            restored = Path(self.temp.name) / 'restored.db'
            schema.restore_backup(Path(receipt.backup_path), restored)
            with sqlite3.connect(restored) as conn:
                self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='wal-only'").fetchone()[0], 'present')
                self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name='infra_assets'").fetchone())
            with self.assertRaises(FileExistsError):
                schema.restore_backup(Path(receipt.backup_path), restored)

    def test_restore_refuses_orphaned_destination_wal(self):
        receipt = schema.migrate(self.path)
        restored = Path(self.temp.name) / 'restore.db'
        sidecar = Path(str(restored) + '-wal')
        sidecar.write_bytes(b'potential pending transaction')
        with self.assertRaises(FileExistsError):
            schema.restore_backup(Path(receipt.backup_path), restored)
        self.assertFalse(restored.exists())
        self.assertEqual(sidecar.read_bytes(), b'potential pending transaction')

    def test_every_connection_enforces_foreign_keys(self):
        schema.migrate(self.path)
        with schema.connect(self.path) as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO infra_components(id,asset_id,component_type,name) VALUES('c','missing','lane','c')")
        self.assertEqual(self.storage._conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)

    def test_applied_version_with_missing_table_is_not_success(self):
        schema.migrate(self.path)
        with sqlite3.connect(self.path) as conn:
            conn.execute('DROP TABLE infra_legacy_links')
        with self.assertRaisesRegex(ValueError, 'schema'):
            schema.migrate(self.path)

    def test_newer_schema_version_is_rejected(self):
        schema.migrate(self.path)
        with sqlite3.connect(self.path) as conn:
            conn.execute("INSERT INTO schema_migrations VALUES(?,'future','2026-10-14T00:00:00+00:00')", (schema.VERSION + 1,))
        with self.assertRaisesRegex(ValueError, 'newer'):
            schema.migrate(self.path)

    def test_backend_import_does_not_load_detection_or_gui(self):
        code = 'import sys; from services.storage import LocalStorage; from services.infra.repository import InfraRepository; assert not any(m in sys.modules for m in ("cv2","torch","tkinter","services.detection_service"))'
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_storage_does_not_implicitly_migrate_real_database(self):
        with sqlite3.connect(self.path) as conn:
            self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'infra_%'").fetchall())


if __name__ == '__main__':
    unittest.main()

class InfraRelationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'relations.db'
        schema.migrate(self.path)
        self.context = schema.connect(self.path)
        self.conn = self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.conn.execute("INSERT INTO infra_sources(id,kind,imported_at) VALUES('s','simulated','2026-10-14T00:00:00+00:00')")
        for asset, kind in [('r1','road'),('r2','road'),('b1','bridge'),('t1','tunnel')]:
            self.conn.execute('INSERT INTO infra_assets(id,asset_type,name,source_id) VALUES(?,?,?,?)', (asset,kind,asset,'s'))
            self.conn.execute('INSERT INTO infra_components(id,asset_id,component_type,name) VALUES(?,?,?,?)', (asset+'c',asset,'section',asset))
        self.conn.execute("INSERT INTO infra_standards(id,code,edition,title) VALUES('std','TEST-ONLY','synthetic','Test metadata, no normative formula')")

    def inspection(self, ident, asset='r1', component='r1c'):
        self.conn.execute("INSERT INTO infra_inspections(id,asset_id,component_id,observed_at,recorded_at,method,source_id,source_record_id) VALUES(?,?,?,'2026-01-01T00:00:00+00:00','2026-10-14T00:00:00+00:00','test','s',?)", (ident,asset,component,ident))
        self.conn.execute("INSERT INTO infra_observations(id,inspection_id,metric_code,raw_value,value,unit) VALUES(?,?,'IRI',0,0,'m/km')", (ident+'o',ident))

    def assessment(self, ident, asset='r1', component='r1c'):
        self.conn.execute("INSERT INTO infra_assessments VALUES(?,?,?,'2026-01-01T00:00:00+00:00','std','{}','hash','test','insufficient_data')", (ident,asset,component))

    def forecast(self, ident, component='r1c'):
        self.conn.execute("INSERT INTO infra_forecasts (id,component_id,metric_code,origin_time,horizon_months,model_version,input_hash,values_json,limitations_json,status) VALUES(?,?,'IRI','2026-01-01T00:00:00+00:00',12,'test','hash','[]','[]','insufficient_data')", (ident,component))

    def maintenance(self, ident, asset='r1', component='r1c'):
        self.conn.execute("INSERT INTO infra_maintenance(id,candidate_id,asset_id,component_id,action,currency,status) VALUES(?,'candidate',?,?,'test only','CNY','draft')", (ident,asset,component))

    def test_asset_component_cross_ownership_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.inspection('wrong','r1','r2c')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO infra_components(id,asset_id,parent_id,component_type,name) VALUES('wrong','r1','r2c','lane','wrong')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE infra_assets SET parent_id='b1' WHERE id='r1'")

    def test_asset_and_component_cycles_rejected(self):
        self.conn.execute("UPDATE infra_assets SET parent_id='r2' WHERE id='r1'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE infra_assets SET parent_id='r1' WHERE id='r2'")
        self.conn.execute("INSERT INTO infra_components(id,asset_id,parent_id,component_type,name) VALUES('child','r1','r1c','lane','child')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE infra_components SET parent_id='child' WHERE id='r1c'")

    def test_multiple_analysis_references_round_trip(self):
        self.inspection('i1'); self.inspection('i2')
        for n in ('1','2'):
            self.assessment('a'+n); self.forecast('f'+n)
            self.conn.execute('INSERT INTO infra_assessment_inputs VALUES(?,?)', ('a'+n,'i'+n+'o'))
        self.maintenance('m')
        for n in ('1','2'):
            self.conn.execute('INSERT INTO infra_maintenance_assessments VALUES(?,?)', ('m','a'+n))
            self.conn.execute('INSERT INTO infra_maintenance_forecasts VALUES(?,?)', ('m','f'+n))
        ids = self.conn.execute('SELECT observation_id FROM infra_maintenance_assessments m JOIN infra_assessment_inputs a USING(assessment_id) WHERE m.maintenance_id=? ORDER BY observation_id', ('m',)).fetchall()
        self.assertEqual([r[0] for r in ids], ['i1o','i2o'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM infra_maintenance_forecasts').fetchone()[0], 2)

    def test_cross_asset_analysis_references_rejected(self):
        self.inspection('other','r2','r2c'); self.assessment('a1')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO infra_assessment_inputs VALUES('a1','othero')")
        self.assessment('a2','r2','r2c'); self.forecast('f2','r2c'); self.maintenance('m')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO infra_maintenance_assessments VALUES('m','a2')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO infra_maintenance_forecasts VALUES('m','f2')")

    def test_relationship_ownership_cannot_change_after_linking(self):
        self.inspection('i1'); self.assessment('a1'); self.maintenance('m'); self.forecast('f1')
        self.conn.execute("INSERT INTO infra_assessment_inputs VALUES('a1','i1o')")
        self.conn.execute("INSERT INTO infra_maintenance_assessments VALUES('m','a1')")
        self.conn.execute("INSERT INTO infra_maintenance_forecasts VALUES('m','f1')")
        for sql in ["UPDATE infra_inspections SET asset_id='r2',component_id='r2c' WHERE id='i1'", "UPDATE infra_assessments SET asset_id='r2',component_id='r2c' WHERE id='a1'", "UPDATE infra_forecasts SET component_id='r2c' WHERE id='f1'", "UPDATE infra_maintenance SET asset_id='r2',component_id='r2c' WHERE id='m'"]:
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(sql)

    def test_physical_values_reject_text_infinity_and_fractional_horizon(self):
        self.inspection('i1')
        for column, value in [('surveyed_area_m2', 'unknown'), ('surveyed_length_m', float('inf')), ('chainage_start_m', '100m')]:
            with self.subTest(column=column), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(f'UPDATE infra_inspections SET {column}=? WHERE id=?', (value, 'i1'))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO infra_forecasts (id,component_id,metric_code,origin_time,horizon_months,model_version,input_hash,values_json,limitations_json,status) VALUES('f','r1c','IRI','2026-01-01T00:00:00+00:00',1.5,'test','hash','[]','[]','insufficient_data')")

    def test_null_values_preserved_separately_from_zero(self):
        self.inspection('i1')
        self.conn.execute("INSERT INTO infra_observations(id,inspection_id,metric_code,raw_value,value,missing_reason) VALUES('missing','i1','IRI',NULL,NULL,'not measured')")
        rows = self.conn.execute('SELECT value FROM infra_observations ORDER BY id').fetchall()
        self.assertEqual([r[0] for r in rows], [0.0, None])
