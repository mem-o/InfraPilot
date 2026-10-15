"""Generic storage chain, explicitly not bridge/tunnel algorithms or field validation."""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from services.infra.assessment import assess_condition
from services.infra.contracts import ImportBatch
from services.infra.maintenance import propose_maintenance
from services.infra.repository import InfraRepository
from services.infra.vehicle import prepare_vehicle
from test_vehicle_import import mapping, row
from infra_maintenance_fixtures import catalog


class ExtensibilityTests(unittest.TestCase):
    def test_three_asset_types_reuse_chain_and_do_not_invent_algorithms_or_work_orders(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory); repo=InfraRepository(path/'business.db'); repo.migrate()
            records=[row(source_record_id=kind,asset_id=kind,asset_type=kind,component_id=kind+'-component',
                         component_type=component) for kind,component in
                     [('road','pavement'),('bridge','girder'),('tunnel','lining')]]
            recording=path/'three-types.jsonl'
            recording.write_text('\n'.join(json.dumps(r) for r in records))
            batch=prepare_vehicle(recording,mapping=mapping()); self.assertEqual(batch.errors,[])
            components={c['name']:c for c in batch.entities['components']}
            history=[]
            for kind in ('road','bridge','tunnel'):
                component=components[kind+'-component']
                history.append({'id':'history:'+kind,'candidate_id':'historical:synthetic-vehicle-1:historical:'+kind,
                    'asset_id':component['asset_id'],'component_id':component['id'],
                    'source_record_id':'historical:'+kind,'action':'synthetic recorded inspection follow-up',
                    'performed_at':'2024-01-01T00:00:00Z','status':'performed','currency':'unknown',
                    'assumptions_json':{'kind':'synthetic historical event','effect':'unknown'}})
            batch=replace(batch,entities={**batch.entities,'maintenance_history':history},id='',content_hash='')
            repo.apply_import(batch,operation_id='synthetic-chain',expected_hash=repo.snapshot_hash())
            assessments=[]
            for kind in ('road','bridge','tunnel'):
                component=components[kind+'-component']
                assessment=assess_condition(repo,component['id'],as_of='2025-12-31T00:00:00Z',
                    standard_id='JTG 5210-2018',metrics=['RQI'])
                self.assertEqual(assessment.status,'insufficient_data' if kind=='road' else 'not_applicable')
                self.assertTrue(assessment.missing_inputs)
                self.assertEqual(propose_maintenance([assessment],forecasts=[],budget=1000,cost_catalog=catalog()),[])
                assessments.append(assessment)
            repo.save_analysis(assessments,[],operation_id='synthetic-analysis',expected_hash=repo.snapshot_hash())
            with sqlite3.connect(repo.db_path) as conn:
                chain=conn.execute('''SELECT a.asset_type,c.component_type,i.source_record_id,s.status,m.status
                    FROM infra_assets a JOIN infra_components c ON c.asset_id=a.id
                    JOIN infra_inspections i ON i.component_id=c.id
                    JOIN infra_assessments s ON s.component_id=c.id
                    JOIN infra_maintenance m ON m.component_id=c.id ORDER BY a.asset_type''').fetchall()
                self.assertEqual(chain,[('bridge','girder','bridge','not_applicable','performed'),
                    ('road','pavement','road','insufficient_data','performed'),
                    ('tunnel','lining','tunnel','not_applicable','performed')])
                self.assertEqual(conn.execute('SELECT count(*) FROM infra_maintenance_assessments').fetchone()[0],0)
                self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
