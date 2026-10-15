"""T5 confirmed commands and honest cross-filesystem recovery; temp DBs only."""
import csv
import importlib
import importlib.util
import json
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from services.infra import schema
from services.infra.contracts import ImportBatch, canonical_json
from services.infra.repository import InfraRepository
from services.decision_support import generate_maintenance_plans
from services.dispatch_order import CSV_HEADERS
from services.storage import LocalStorage
from infra_maintenance_fixtures import load_physical, catalog

ROOT=Path(__file__).resolve().parents[1]
BASE='0d311a424aaf46054aeb7b99d6cf55bf1f569173'


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name); self.storage=LocalStorage(self.path/'business.db'); self.addCleanup(self.storage.close)
        self.repo=InfraRepository(self.storage.db_path); self.repo.migrate()
        self.assessments,self.forecasts=load_physical(self.repo)
        now=datetime.now()
        for ident,level,score,days,status in [('h','高',88,0,'new'),('m','中',55,2,'new'),('l','低',15,29,'new'),
                                           ('old','高',99,31,'new'),('done','高',99,0,'approved')]:
            self.storage.save_inspection({'id':ident,'severity_level':level,'severity_score':score,
              'dominant_label':'crack','created_at':(now-timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S'),'status':status})

    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('services.decision_execution'),'four confirmed command executor is missing')
        return importlib.import_module('services.decision_execution')

    def candidate(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.maintenance'),'maintenance proposal feature is missing')
        return importlib.import_module('services.infra.maintenance').propose_maintenance(
          self.assessments,forecasts=self.forecasts,budget=2000,cost_catalog=catalog())[0]

    def payload(self,command):
        if command=='dispatch_legacy_plan':
            self.assertTrue(callable(getattr(self.storage,'decision_snapshot',None)),'consistent displayed-plan snapshot is missing')
            snapshot=self.storage.decision_snapshot()
            plan=generate_maintenance_plans(snapshot['inspections'],snapshot['settings']['monthly_budget'])[0]
            return {'plan':plan,'inspections':[r for r in snapshot['inspections'] if r['id'] in plan['linked_inspection_ids']]}
        if command=='save_analysis': return {'assessments':[a.to_dict() for a in self.assessments],'forecasts':[f.to_dict() for f in self.forecasts]}
        if command=='approve_maintenance': return {'candidate':self.candidate().to_dict(),**self.payload('save_analysis')}
        if command=='import_batch':
            batch=ImportBatch({'id':'manual-new','kind':'manual'},{'assets':[{'id':'new','asset_type':'road','name':'New'}]})
            batch=replace(batch,id='preview:one',content_hash=batch.computed_hash(),target_snapshot_hash=self.repo.snapshot_hash())
            return {'batch':batch.to_dict(),'content_hash':batch.content_hash}
        raise AssertionError(command)

    def execute(self,command,payload=None,op='operation',expected=None):
        return self.api().execute_confirmed(command,self.payload(command) if payload is None else payload,
          operation_id=op,expected_hash=expected or self.repo.snapshot_hash(),repo=self.repo,storage=self.storage,output_dir=self.path/'orders')

    def rows(self,table):
        with schema.connect(self.repo.db_path) as conn: return [dict(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY 1')]

    def test_old_plan_numeric_fields_and_30_day_new_snapshot_regression(self):
        self.assertTrue(callable(getattr(self.storage,'decision_snapshot',None)),'consistent displayed-plan snapshot is missing')
        snapshot=self.storage.decision_snapshot()
        self.assertEqual(snapshot['target_hash'],self.repo.snapshot_hash())
        self.assertEqual([r['id'] for r in snapshot['inspections']],['h','m','l'])
        plans=generate_maintenance_plans(snapshot['inspections'],500)
        self.assertEqual([(p['plan_id'],p['estimated_cost'],p['risk_reduction'],p['priority']) for p in plans],
          [('方案-001',133,43,1),('方案-002',78,29,2),('方案-003',35,16,3)])
        receipt=self.execute('dispatch_legacy_plan')
        decision=receipt['decision']; self.assertEqual(decision['estimated_cost'],133)
        self.assertEqual(json.loads(self.storage.list_decisions()[0]['linked_inspection_ids']),['h','m'])
        self.assertEqual({r['id']:r['status'] for r in self.storage.list_inspections()},
          {'h':'approved','m':'approved','l':'new','old':'new','done':'approved'})
        with Path(decision['dispatch_csv_path']).open(encoding='utf-8-sig',newline='') as stream:
            reader=csv.DictReader(stream); self.assertEqual(reader.fieldnames,CSV_HEADERS); rows=list(reader)
        self.assertEqual([r['检测记录编号'] for r in rows],['h','m']); self.assertEqual(rows[0]['预计成本(万)'],'133')
        text=Path(decision['dispatch_text_path']).read_text(); self.assertIn('预计成本：133 万',text); self.assertIn('风险降低率：43%',text)

    def test_four_commands_same_operation_replay_and_changed_payload_conflict(self):
        for command in ('dispatch_legacy_plan','save_analysis','approve_maintenance','import_batch'):
            with self.subTest(command=command):
                payload=self.payload(command); expected=self.repo.snapshot_hash(); op='replay-'+command
                first=self.execute(command,payload,op,expected); state=self.repo.snapshot_hash()
                self.assertEqual(self.execute(command,payload,op,expected),first); self.assertEqual(self.repo.snapshot_hash(),state)
                changed=deepcopy(payload)
                if command=='dispatch_legacy_plan': changed['plan']['plan_name']='forged'
                elif command=='save_analysis': changed['assessments'][0]['limitations'].append('changed')
                elif command=='approve_maintenance': changed['candidate']['cost']=1
                else: changed['batch']['entities']['assets'][0]['name']='different'
                with self.assertRaises(ValueError): self.execute(command,changed,op,expected)
        self.assertEqual(len(self.storage.list_decisions()),1)

    def test_four_commands_reject_stale_target_without_business_writes(self):
        for command in ('dispatch_legacy_plan','save_analysis','approve_maintenance','import_batch'):
            payload=self.payload(command); expected=self.repo.snapshot_hash(); self.storage.set_setting('changed',command)
            before=self.repo.snapshot_hash()
            with self.subTest(command=command),self.assertRaisesRegex(ValueError,'[Ss]tale|snapshot'): self.execute(command,payload,'stale-'+command,expected)
            self.assertEqual(self.repo.snapshot_hash(),before)

    def test_save_complete_metadata_all_links_and_approve_all_actions_atomically(self):
        payload=self.payload('approve_maintenance'); receipt=self.execute('approve_maintenance',payload)
        self.assertEqual(receipt['state'],'committed'); self.assertEqual(len(receipt['maintenance_ids']),2)
        self.assertEqual([json.loads(r['result_json']) for r in self.rows('infra_assessments')],
          [a.to_dict() for a in sorted(self.assessments,key=lambda a:a.id)])
        self.assertEqual([json.loads(r['result_json']) for r in self.rows('infra_forecasts')],
          [f.to_dict() for f in sorted(self.forecasts,key=lambda f:f.id)])
        for row in self.rows('infra_maintenance'):
            self.assertEqual(row['status'],'approved'); self.assertIsNone(row['performed_at']); self.assertIsNone(row['source_id'])
            self.assertEqual(json.loads(row['proposal_json']),payload['candidate'])
        self.assertEqual(len(self.rows('infra_maintenance_assessments')),4); self.assertEqual(len(self.rows('infra_maintenance_forecasts')),4)
        self.assertEqual(len(self.rows('infra_forecast_inputs')),sum(len(f.input_ids) for f in self.forecasts))

    def test_forged_partial_mismatched_snapshot_and_candidate_are_rejected(self):
        original=self.payload('approve_maintenance')
        for mode in ('score','source_snapshot','missing_basis','candidate_quantity','wrong_owner','foreign_observation','input_hash'):
            payload=deepcopy(original)
            if mode=='score': payload['assessments'][0]['metrics']['PCI']['value']=1
            elif mode=='source_snapshot': payload['forecasts'][0]['input_snapshot']['features']['latest_iri']=99
            elif mode=='missing_basis': payload['forecasts'].pop()
            elif mode=='candidate_quantity': payload['candidate']['actions'][0]['quantity']=999
            elif mode=='wrong_owner': payload['candidate']['asset_id']='other'
            elif mode=='foreign_observation': payload['assessments'][0]['input_ids']=['not-real']
            else: payload['forecasts'][0]['input_hash']='0'*64
            before=self.repo.snapshot_hash()
            with self.subTest(mode=mode),self.assertRaises(ValueError): self.execute('approve_maintenance',payload,'forged-'+mode)
            self.assertEqual(self.repo.snapshot_hash(),before)

    def test_budget_unknown_quote_and_changed_saved_basis_not_approvable(self):
        module=importlib.import_module('services.infra.maintenance') if importlib.util.find_spec('services.infra.maintenance') else None
        self.assertIsNotNone(module,'maintenance proposal feature is missing')
        for budget,quotes in [(10,catalog()),(2000,{**catalog(),'quotes':{}})]:
            candidate=module.propose_maintenance(self.assessments,forecasts=self.forecasts,budget=budget,cost_catalog=quotes)[0]
            with self.assertRaises(ValueError): self.execute('approve_maintenance',{'candidate':candidate.to_dict(),**self.payload('save_analysis')})
        self.execute('save_analysis',op='save')
        with schema.connect(self.repo.db_path) as conn: conn.execute("UPDATE infra_assessments SET result_json='{}'")
        with self.assertRaises(ValueError): self.execute('approve_maintenance',op='approve')

    def test_four_commands_transaction_rollback_is_atomic(self):
        for command,table in [('dispatch_legacy_plan','decisions'),('save_analysis','infra_forecasts'),
                              ('approve_maintenance','infra_maintenance_forecasts'),('import_batch','infra_assets')]:
            with self.subTest(command=command):
                payload=self.payload(command); expected=self.repo.snapshot_hash()
                with schema.connect(self.repo.db_path) as conn:
                    conn.execute(f"CREATE TRIGGER fail_t5_{command} BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'injected rollback'); END")
                before=self.repo.snapshot_hash()
                with self.assertRaises(sqlite3.IntegrityError): self.execute(command,payload,'rollback-'+command,expected)
                self.assertEqual(self.repo.snapshot_hash(),before)
                with schema.connect(self.repo.db_path) as conn: conn.execute('DROP TRIGGER fail_t5_'+command)
                self.assertEqual(self.execute(command,payload,'rollback-'+command,expected)['state'],'committed')

    def test_export_failure_before_generation_no_approval(self):
        api=self.api(); payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        with patch.object(api,'export_dispatch_order',side_effect=OSError('before generation')),self.assertRaises(OSError):
            self.execute('dispatch_legacy_plan',payload,'before-files',expected)
        self.assertEqual(self.storage.list_decisions(),[]); self.assertEqual(self.repo.snapshot_hash(),expected)
        row=next(r for r in self.rows('infra_operations') if r['operation_id']=='before-files')
        self.assertEqual(row['state'],'pending_export')
        self.assertEqual(self.execute('dispatch_legacy_plan',payload,'before-files',expected)['state'],'committed')

    def test_export_failure_after_generation_no_approval(self):
        api=self.api(); original=api.export_dispatch_order; payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        def fail(*args,**kwargs): original(*args,**kwargs); raise OSError('after generation')
        with patch.object(api,'export_dispatch_order',side_effect=fail),self.assertRaises(OSError): self.execute('dispatch_legacy_plan',payload,'after-files',expected)
        self.assertEqual(self.storage.list_decisions(),[]); self.assertEqual(self.repo.snapshot_hash(),expected)
        self.assertEqual(self.execute('dispatch_legacy_plan',payload,'after-files',expected)['state'],'committed')

    def test_restart_recovers_receipt_before_transaction_crash(self):
        api=self.api(); payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        with patch.object(api,'_commit_dispatch',side_effect=RuntimeError('before transaction')),self.assertRaises(RuntimeError):
            self.execute('dispatch_legacy_plan',payload,'crash-before',expected)
        self.assertEqual(self.storage.list_decisions(),[])
        restarted=InfraRepository(self.repo.db_path)
        receipt=api.execute_confirmed('dispatch_legacy_plan',payload,operation_id='crash-before',expected_hash=expected,
            repo=restarted,storage=self.storage,output_dir=self.path/'orders')
        self.assertEqual(receipt['state'],'committed'); self.assertEqual(len(self.storage.list_decisions()),1)
        self.assertEqual(self.execute('dispatch_legacy_plan',payload,'crash-before',expected),receipt)

    def test_post_commit_crash_returns_durable_receipt_no_duplicate(self):
        api=self.api(); original=api._commit_dispatch; payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        def crash(*args,**kwargs): original(*args,**kwargs); raise RuntimeError('after commit')
        with patch.object(api,'_commit_dispatch',side_effect=crash),self.assertRaises(RuntimeError): self.execute('dispatch_legacy_plan',payload,'committed-crash',expected)
        stored=next(r for r in self.rows('infra_operations') if r['operation_id']=='committed-crash')
        self.assertEqual(stored['state'],'committed'); receipt=json.loads(stored['receipt_json'])
        self.assertEqual(self.execute('dispatch_legacy_plan',payload,'committed-crash',expected),receipt)
        self.assertEqual(len(self.storage.list_decisions()),1)

    def test_pending_operation_changed_destination_or_payload_rejected_and_stale_recovery_needs_review(self):
        api=self.api(); payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        with patch.object(api,'export_dispatch_order',side_effect=OSError('failure')),self.assertRaises(OSError): self.execute('dispatch_legacy_plan',payload,'pending',expected)
        with self.assertRaises(ValueError): api.issue_plan(self.storage,payload['plan'],payload['inspections'],self.path/'other',operation_id='pending',expected_hash=expected)
        changed=deepcopy(payload); changed['plan']['estimated_cost']=1
        with self.assertRaises(ValueError): self.execute('dispatch_legacy_plan',changed,'pending',expected)
        self.storage.set_setting('monthly_budget',1)
        receipt=self.execute('dispatch_legacy_plan',payload,'pending',expected)
        self.assertEqual(receipt['state'],'needs_review'); self.assertEqual(self.storage.list_decisions(),[])

    def test_partial_atomic_publish_recovers_and_tampered_artifact_needs_review(self):
        api=self.api(); payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash(); original=api.os.replace; calls=[]
        def crash(source,destination):
            calls.append(str(destination))
            if len(calls)==2: raise OSError('between files')
            return original(source,destination)
        with patch.object(api.os,'replace',side_effect=crash),self.assertRaises(OSError): self.execute('dispatch_legacy_plan',payload,'partial',expected)
        self.assertEqual(self.storage.list_decisions(),[])
        receipt=self.execute('dispatch_legacy_plan',payload,'partial',expected); self.assertEqual(receipt['state'],'committed')
        Path(receipt['decision']['dispatch_text_path']).write_text('tampered')
        review=self.execute('dispatch_legacy_plan',payload,'partial',expected)
        self.assertEqual(review['state'],'needs_review'); self.assertEqual(len(self.storage.list_decisions()),1)
        self.assertEqual(Path(receipt['decision']['dispatch_text_path']).read_text(),'tampered')

    def test_dispatch_forged_plan_and_missing_inspection_rejected(self):
        payload=self.payload('dispatch_legacy_plan'); payload['plan']['risk_reduction']=95
        with self.assertRaises(ValueError): self.execute('dispatch_legacy_plan',payload)
        payload=self.payload('dispatch_legacy_plan'); payload['inspections'].pop()
        with self.assertRaises(ValueError): self.execute('dispatch_legacy_plan',payload)

    def test_historical_performed_import_never_formal_approval_or_proposal(self):
        batch=ImportBatch({'id':'history','kind':'manual'},{'maintenance_history':[{'id':'historical-one',
          'asset_id':'r','component_id':'c','candidate_id':'historical:history:one','source_record_id':'one',
          'action':'overlay','performed_at':'2024-06-01T00:00:00Z','currency':'unknown','status':'performed'}]})
        expected=self.repo.snapshot_hash(); batch=replace(batch,id='history-preview',content_hash=batch.computed_hash(),target_snapshot_hash=expected)
        receipt=self.execute('import_batch',{'batch':batch.to_dict(),'content_hash':batch.content_hash},'history',expected)
        self.assertEqual(receipt['state'],'committed'); row=self.rows('infra_maintenance')[0]
        self.assertEqual(row['status'],'performed'); self.assertIsNone(row['proposal_json'])
        bad=deepcopy(batch.to_dict()); bad['entities']['maintenance_history'][0]['proposal_json']={'forged':'approval'}
        bad_batch=ImportBatch(**bad); bad=replace(bad_batch,content_hash=bad_batch.computed_hash(),target_snapshot_hash=self.repo.snapshot_hash())
        with self.assertRaises(ValueError): self.execute('import_batch',{'batch':bad.to_dict(),'content_hash':bad.content_hash},'bad-history')

    def test_exact_committed_v3_incremental_migration_preserves_rows(self):
        oldroot=self.path/'committed-v3'; oldroot.mkdir()
        for relative in ('app_config.py','services/__init__.py','services/storage.py','services/infra/__init__.py',
                         'services/infra/contracts.py','services/infra/schema.py','services/infra/repository.py',
                         'services/infra/assessment.py','services/infra/standards.py','services/infra/prediction.py',
                         'services/infra/imports.py'):
            path=oldroot/relative; path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(subprocess.check_output(['git','show',BASE+':'+relative],cwd=ROOT))
        olddb=self.path/'v3.db'
        (oldroot/'infra_maintenance_fixtures.py').write_bytes((ROOT/'tests/infra_maintenance_fixtures.py').read_bytes())
        code = """
from pathlib import Path
import sys
from services.storage import LocalStorage
from services.infra.repository import InfraRepository
from services.infra import schema
from services.infra.contracts import canonical_json, ImportBatch
from infra_maintenance_fixtures import load_physical
from services.infra.imports import prepare_ltpp
p=Path(sys.argv[1]); s=LocalStorage(p); s.set_setting('monthly_budget',777)
s.save_inspection({'id':'legacy'}); s.save_decision({'id':'old-decision'})
s.save_ai_analysis({'old':True},{'analysis':{'text':'old'},'model':'old','usage':{}})
r=InfraRepository(p); r.migrate(); assert schema.VERSION==3
assessments,forecasts=load_physical(r)
root=Path(sys.argv[2])
mapping=__import__('json').loads((root/'tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json').read_text())
actual=prepare_ltpp(root/'docs/infra/evidence/ltpp-sdr40-az1024/iri_per_run_joined.jsonl',mapping)
r.apply_import(actual,operation_id='actual-v3-source',expected_hash=r.snapshot_hash())
with schema.connect(p) as conn:
    assert conn.execute("SELECT count(*) FROM infra_maintenance m JOIN infra_sources s ON s.id=m.source_id WHERE s.kind='ltpp'").fetchone()[0]==8
history=[{'id':'history-'+str(n),'asset_id':'r','component_id':'c','candidate_id':'historical:s:'+str(n),
    'source_record_id':str(n),'action':'overlay','performed_at':'2024-06-01T00:00:00Z','currency':'unknown','status':'performed'} for n in range(8)]
r.apply_import(ImportBatch({'id':'s','kind':'simulated','units_description':canonical_json({'maintenance_coverage':'unknown'})},
    {'maintenance_history':history}),operation_id='old-history',expected_hash=r.snapshot_hash())
with schema.connect(p) as conn:
    conn.execute("INSERT INTO infra_standards (id,code,edition,title) VALUES('old-standard','test','1','Synthetic old standard')")
    for a in assessments:
        conn.execute('INSERT INTO infra_assessments VALUES(?,?,?,?,?,?,?,?,?)',(a.id,'r','c',a.as_of,'old-standard',canonical_json(a),'oldhash','old-algorithm',a.status))
        for oid in a.input_ids: conn.execute('INSERT INTO infra_assessment_inputs VALUES(?,?)',(a.id,oid))
    for f in forecasts:
        conn.execute('INSERT INTO infra_forecasts VALUES(?,?,?,?,?,?,?,?,?,?)',(f.id,'c','iri',f.origin_time,12,'old-model','oldhash',canonical_json(f.values),canonical_json(f.limitations),f.status))
    conn.execute('INSERT INTO infra_maintenance_assessments VALUES(?,?)',('history-0',assessments[0].id))
    conn.execute('INSERT INTO infra_maintenance_forecasts VALUES(?,?)',('history-0',forecasts[0].id))
s.close()
"""
        subprocess.run([sys.executable,'-c',code,str(olddb),str(ROOT)],cwd=oldroot,check=True)
        with sqlite3.connect(olddb) as conn:
            before={r[0]:conn.execute('SELECT * FROM "'+r[0]+'"').fetchall() for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            definitions=dict(conn.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
        receipt=schema.migrate(olddb); self.assertEqual((receipt.from_version,receipt.to_version),(3,4))
        with sqlite3.connect(olddb) as conn:
            for table,rows in before.items():
                if table=='schema_migrations': self.assertEqual(conn.execute('SELECT * FROM schema_migrations WHERE version<=3').fetchall(),rows)
                else: self.assertEqual(canonical_json([tuple(r[:len(rows[0])]) for r in conn.execute('SELECT * FROM "'+table+'"')] if rows else []),canonical_json(rows))
            after=dict(conn.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
            for name,value in definitions.items():
                if name not in ('infra_forecasts','infra_maintenance'): self.assertEqual(after[name],value)
            self.assertEqual(conn.execute("SELECT count(*) FROM infra_maintenance m JOIN infra_sources s ON s.id=m.source_id WHERE s.kind='ltpp' AND m.proposal_json IS NULL").fetchone()[0],8)
            self.assertTrue(all(r[0] is None for r in conn.execute('SELECT result_json FROM infra_forecasts')))
        print('T5 exact-v3 preservation:',canonical_json({'base':BASE,'versions':[3,4],
            'preserved_rows':{table:len(rows) for table,rows in before.items()},'actual_performed_events_preserved':8,
            'old_migration_rows_preserved':3,'backup_verified':True,'added_nullable_columns':['result_json','proposal_json']}))
        self.assertTrue(Path(receipt.backup_path).exists())
        with sqlite3.connect(receipt.backup_path) as backup:
            self.assertEqual(dict(backup.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL")),definitions)
            for table,rows in before.items():
                self.assertEqual(canonical_json(backup.execute('SELECT * FROM "'+table+'"').fetchall()),canonical_json(rows))

    def test_legacy_dashboard_read_does_not_migrate_and_dispatch_requires_explicit_upgrade(self):
        storage=LocalStorage(self.path/'legacy.db'); self.addCleanup(storage.close)
        storage.save_inspection({'id':'legacy','severity_level':'高','severity_score':90})
        self.assertTrue(callable(getattr(storage,'decision_snapshot',None)),'consistent displayed-plan snapshot is missing')
        snapshot=storage.decision_snapshot(); self.assertTrue(snapshot['needs_migration'])
        with sqlite3.connect(storage.db_path) as conn: self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name='schema_migrations'").fetchone())
        plan=generate_maintenance_plans(snapshot['inspections'],500)[0]
        with self.assertRaisesRegex(ValueError,'migrat'): self.api().issue_plan(storage,plan,snapshot['inspections'],self.path/'legacy-orders',operation_id='legacy',expected_hash=snapshot['target_hash'])
        receipt=InfraRepository(storage.db_path).migrate(); self.assertTrue(Path(receipt.backup_path).exists())
        refreshed=storage.decision_snapshot(); self.assertFalse(refreshed['needs_migration']); self.assertNotEqual(refreshed['target_hash'],snapshot['target_hash'])

    def test_import_same_confirmation_hash_cannot_hide_changed_business_payload(self):
        import inspect
        self.assertIn('confirmation_hash',inspect.signature(self.repo.apply_import).parameters,'confirmed import metadata binding is missing')
        payload=self.payload('import_batch'); batch=ImportBatch(**payload['batch']); expected=self.repo.snapshot_hash()
        self.repo.apply_import(batch,operation_id='explicit-confirmation',expected_hash=expected,confirmation_hash='a'*64)
        altered=deepcopy(batch.to_dict()); altered['entities']['assets'][0]['name']='forged'
        altered_batch=ImportBatch(**altered); altered_batch=replace(altered_batch,content_hash=altered_batch.computed_hash())
        with self.assertRaisesRegex(ValueError,'operation_id'):
            self.repo.apply_import(altered_batch,operation_id='explicit-confirmation',expected_hash=expected,confirmation_hash='a'*64)

    def test_import_confirmation_replay_binds_preview_id_and_target_metadata(self):
        payload=self.payload('import_batch'); expected=self.repo.snapshot_hash()
        self.execute('import_batch',payload,'preview-bound',expected)
        changed=deepcopy(payload); changed['batch']['id']='other-preview'
        with self.assertRaises(ValueError): self.execute('import_batch',changed,'preview-bound',expected)
        with self.assertRaises(ValueError): self.execute('import_batch',payload,'preview-bound',self.repo.snapshot_hash())

    def test_pending_receipt_tampering_needs_review_without_false_approval(self):
        api=self.api(); payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        with patch.object(api,'export_dispatch_order',side_effect=OSError('before files')),self.assertRaises(OSError):
            self.execute('dispatch_legacy_plan',payload,'receipt-corrupt',expected)
        with schema.connect(self.repo.db_path) as conn:
            row=conn.execute("SELECT receipt_json FROM infra_operations WHERE operation_id='receipt-corrupt'").fetchone()
            receipt=json.loads(row[0]); receipt['decision']['estimated_cost']=1
            conn.execute("UPDATE infra_operations SET receipt_json=? WHERE operation_id='receipt-corrupt'",(canonical_json(receipt),))
        result=self.execute('dispatch_legacy_plan',payload,'receipt-corrupt',expected)
        self.assertEqual(result['state'],'needs_review'); self.assertEqual(self.storage.list_decisions(),[])

    def test_target_change_during_export_needs_review_and_no_approval(self):
        api=self.api(); export=api.export_dispatch_order; payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        def change(*args,**kwargs):
            result=export(*args,**kwargs); self.storage.set_setting('monthly_budget',1); return result
        with patch.object(api,'export_dispatch_order',side_effect=change): receipt=self.execute('dispatch_legacy_plan',payload,'during-export',expected)
        self.assertEqual(receipt['state'],'needs_review'); self.assertEqual(self.storage.list_decisions(),[])

    def test_double_click_concurrent_dispatch_has_one_decision_and_receipt(self):
        from concurrent.futures import ThreadPoolExecutor
        payload=self.payload('dispatch_legacy_plan'); expected=self.repo.snapshot_hash()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.execute('dispatch_legacy_plan',payload,'double-click',expected),range(2)))
        self.assertEqual(results[0],results[1]); self.assertEqual(len(self.storage.list_decisions()),1)

    def test_other_commands_recover_committed_receipt_after_lost_response(self):
        for command in ('save_analysis','approve_maintenance','import_batch'):
            payload=self.payload(command); expected=self.repo.snapshot_hash(); operation='lost-'+command
            name='apply_import' if command=='import_batch' else command
            original=getattr(self.repo,name)
            def lose(*args,**kwargs): original(*args,**kwargs); raise RuntimeError('lost committed response')
            with patch.object(self.repo,name,side_effect=lose),self.assertRaises(RuntimeError): self.execute(command,payload,operation,expected)
            stored=next(r for r in self.rows('infra_operations') if r['operation_id']==operation)
            self.assertEqual(stored['state'],'committed'); state=self.repo.snapshot_hash()
            restarted=InfraRepository(self.repo.db_path)
            recovered=self.api().execute_confirmed(command,payload,operation_id=operation,expected_hash=expected,
                repo=restarted,storage=self.storage,output_dir=self.path/'orders')
            self.assertEqual(recovered['state'],'committed'); self.assertEqual(self.repo.snapshot_hash(),state)

    def test_analysis_import_service_does_not_load_detector_or_tk(self):
        code="import sys; import services.decision_execution; assert 'cv2' not in sys.modules, 'backend service loaded cv2'; assert 'tkinter' not in sys.modules; assert 'ultralytics' not in sys.modules"
        result=subprocess.run([sys.executable,'-c',code],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_forecast_input_links_enforce_component_ownership(self):
        self.execute('save_analysis',op='save-for-links')
        batch=ImportBatch({'id':'other-source','kind':'manual'}, {'assets':[{'id':'other','asset_type':'road','name':'Other'}],
            'components':[{'id':'other-component','asset_id':'other','component_type':'pavement','name':'Other'}],
            'inspections':[{'id':'other-inspection','asset_id':'other','component_id':'other-component',
                'source_record_id':'other','observed_at':'2025-01-01T00:00:00Z','recorded_at':'2025-01-01T00:00:00Z','method':'profile'}],
            'observations':[{'id':'other-observation','inspection_id':'other-inspection','metric_code':'iri','value':2,'unit':'m/km'}]})
        self.repo.apply_import(batch,operation_id='other-source',expected_hash=self.repo.snapshot_hash())
        with schema.connect(self.repo.db_path) as conn,self.assertRaises(sqlite3.IntegrityError):
            conn.execute('INSERT INTO infra_forecast_inputs VALUES(?,?)',(self.forecasts[0].id,'other-observation'))

    def reject_type_change(self,command,variation):
        payload=self.payload(command)
        if variation=='assessment_zero_bool':
            row=next(r for r in payload['assessments'][0]['input_snapshot']['observations'] if r['value']==0)
            row['value']=False
        elif variation=='forecast_zero_bool': payload['forecasts'][0]['input_snapshot']['features']['past_maintenance_count']=False
        elif variation=='candidate_cost_int': payload['candidate']['cost']=int(payload['candidate']['cost'])
        elif variation=='plan_float': payload['plan']['risk_reduction']=float(payload['plan']['risk_reduction'])
        else: payload['inspections'][0]['offline_mode']=False
        state=self.repo.snapshot_hash(); operations=self.rows('infra_operations')
        with self.assertRaises(ValueError): self.execute(command,payload,'type-'+variation)
        self.assertEqual(self.repo.snapshot_hash(),state); self.assertEqual(self.rows('infra_operations'),operations)

    def test_type_changed_assessment_zero_to_boolean_rejected(self):
        self.reject_type_change('save_analysis','assessment_zero_bool')

    def test_type_changed_forecast_zero_to_boolean_rejected(self):
        self.reject_type_change('save_analysis','forecast_zero_bool')

    def test_type_changed_candidate_cost_float_to_int_rejected(self):
        self.reject_type_change('approve_maintenance','candidate_cost_int')

    def test_type_changed_legacy_plan_integer_to_float_rejected(self):
        self.reject_type_change('dispatch_legacy_plan','plan_float')

    def test_type_changed_legacy_inspection_integer_to_boolean_rejected(self):
        self.reject_type_change('dispatch_legacy_plan','inspection_bool')

    def test_executor_rejects_unknown_command_extra_fields_and_different_database(self):
        api=self.api()
        with self.assertRaises(ValueError): self.execute('arbitrary',{})
        with self.assertRaises(ValueError): self.execute('save_analysis',{**self.payload('save_analysis'),'execute':True})
        other=InfraRepository(self.path/'different.db')
        with self.assertRaises(ValueError): api.execute_confirmed('dispatch_legacy_plan',self.payload('dispatch_legacy_plan'),operation_id='wrong-db',
          expected_hash=self.repo.snapshot_hash(),repo=other,storage=self.storage,output_dir=self.path/'orders')
