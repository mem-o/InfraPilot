"""T11 state/tool boundaries. All business and assistant databases are disposable."""
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace

from services.infra.contracts import ImportBatch, content_hash
from services.mas.contracts import ToolCall, ToolResult


def module(test, name):
    test.assertIsNotNone(importlib.util.find_spec(name), name + ' is not implemented')
    return importlib.import_module(name)


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.api = module(self, 'services.mas.session_store')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'mas_state.sqlite3'
        self.store = self.api.SessionStore(self.path)
        self.addCleanup(self.store.close)
        self.session = self.store.create_session('Synthetic session')
        self.run = self.store.start_run(self.session)

    def test_complete_five_interaction_history_survives_reopen(self):
        expected = []
        for n in range(5):
            raw = {'role':'assistant','content':str(n),'tool_calls':[
                {'id':f'call-{n}','type':'function','function':{'name':'query_data','arguments':'{}'}}]}
            for message in ({'role':'user','content':f'Question {n}'}, raw,
                            {'role':'tool','tool_call_id':f'call-{n}','content':f'Result {n}'},
                            {'role':'assistant','content':f'Answer {n}'}):
                expected.append(message)
                self.store.save_message(self.session, self.run, message)
        self.store.finish_run(self.session, self.run)
        self.store.close()
        reopened = self.api.SessionStore(self.path)
        self.addCleanup(reopened.close)
        history = reopened.history(self.session)
        self.assertEqual([r['message'] for r in history], expected)
        self.assertTrue(all(r['run_id']==self.run and r['session_id']==self.session for r in history))
        self.assertEqual(history, reopened.history(self.session, run_id=self.run))

    def test_immutable_detached_snapshot_reopens_with_target_and_ownership(self):
        payload = {'full_rows':[{'value':n} for n in range(103)], 'total_count':103,
                   'returned_count':2,'filters':{},'source_counts':{'simulated':103}}
        ident = self.store.save_dataset(self.session,self.run,payload,target_hash='original-target')
        payload['full_rows'][0]['value'] = -1
        record = self.store.load_record(self.session,self.run,ident,kind='dataset')
        self.assertEqual(record['payload']['full_rows'][0]['value'],0)
        self.assertEqual(record['content_hash'],content_hash(record['payload']))
        self.assertEqual(record['target_hash'],'original-target')
        record['payload']['full_rows'].clear()
        self.store.close()
        reopened = self.api.SessionStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(len(reopened.load_dataset(self.session,self.run,ident)['full_rows']),103)
        with self.assertRaises(ValueError):
            reopened.register_record(self.session,self.run,'dataset',{'different':1},
                                     target_hash='other',record_id=ident)

    def test_all_state_apis_check_session_run_relationship(self):
        other = self.store.create_session()
        other_run = self.store.start_run(other)
        ident = self.store.save_dataset(self.session,self.run,{'rows':[]},target_hash='target')
        for action in (
            lambda:self.store.save_message(other,self.run,{'role':'user','content':'x'}),
            lambda:self.store.append_event(other,self.run,'x',{}),
            lambda:self.store.save_checkpoint(other,self.run,{}),
            lambda:self.store.load_checkpoint(other,self.run),
            lambda:self.store.save_dataset(other,self.run,{},target_hash='x'),
            lambda:self.store.load_dataset(other,other_run,ident),
            lambda:self.store.load_dataset(self.session,other_run,ident),
            lambda:self.store.finish_run(other,self.run),
            lambda:self.store.history(other,run_id=self.run),
            lambda:self.store.get_run(other,self.run),
            lambda:self.store.increment_counters(other,self.run,model_calls=1),
        ):
            with self.subTest(action=action),self.assertRaises(ValueError): action()
        self.assertEqual(self.store.history(other),[])

    def test_counters_checkpoint_refs_and_pending_steps_are_durable(self):
        ident = self.store.save_dataset(self.session,self.run,{'rows':[1]},target_hash='target')
        self.store.increment_counters(self.session,self.run,model_calls=2,tool_calls=3)
        checkpoint = {'model_calls':2,'tool_calls':3,'pending_steps':[{'tool':'describe_data'}],
                      'model_messages':[{'role':'user','content':'keep'}],'dataset_ids':[ident]}
        self.store.save_checkpoint(self.session,self.run,checkpoint)
        checkpoint['pending_steps'].clear()
        self.store.increment_counters(self.session,self.run,model_calls=1)
        self.store.close()
        reopened = self.api.SessionStore(self.path)
        self.addCleanup(reopened.close)
        loaded = reopened.load_checkpoint(self.session,self.run)
        self.assertEqual((loaded['model_calls'],loaded['tool_calls']),(3,3))
        self.assertEqual(loaded['pending_steps'],[{'tool':'describe_data'}])
        self.assertEqual(loaded['dataset_ids'],[ident])
        self.assertEqual(reopened.get_run(self.session,self.run)['status'],'interrupted')
        reopened.resume_run(self.session,self.run)
        for bad in ({'model_calls':0},{'tool_calls':True},{'dataset_ids':['foreign']}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                reopened.save_checkpoint(self.session,self.run,bad)
        self.assertEqual(reopened.get_run(self.session,self.run)['model_calls'],3)

    def test_second_open_never_steals_live_run(self):
        second = self.api.SessionStore(self.path)
        self.addCleanup(second.close)
        self.assertEqual(second.get_run(self.session,self.run)['status'],'running')
        for action in (
            lambda:second.start_run(self.session),
            lambda:second.resume_run(self.session,self.run),
            lambda:second.increment_counters(self.session,self.run,tool_calls=1),
            lambda:second.finish_run(self.session,self.run),
            lambda:second.save_message(self.session,self.run,{'role':'user','content':'x'}),
        ):
            with self.assertRaises(ValueError): action()
        second.close()
        self.assertEqual(self.store.get_run(self.session,self.run)['status'],'running')
        self.store.increment_counters(self.session,self.run,model_calls=1)

    def test_process_crash_is_interrupted_without_reset_or_replay(self):
        path = Path(self.temp.name) / 'crashed.sqlite3'
        code = '''import os,sys
from services.mas.session_store import SessionStore
s=SessionStore(sys.argv[1]); session=s.create_session(); run=s.start_run(session)
s.increment_counters(session,run,model_calls=4,tool_calls=2)
s.save_checkpoint(session,run,{'pending_steps':[{'action':'calculate'}]})
print(session,run,flush=True); os._exit(0)
'''
        child = subprocess.run([sys.executable,'-c',code,str(path)],capture_output=True,text=True,check=True)
        session,run = child.stdout.strip().split()
        reopened = self.api.SessionStore(path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get_run(session,run)['status'],'interrupted')
        with self.assertRaises(ValueError): reopened.start_run(session)
        reopened.resume_run(session,run)
        saved = reopened.load_checkpoint(session,run)
        self.assertEqual((saved['model_calls'],saved['tool_calls']),(4,2))
        self.assertEqual(saved['pending_steps'],[{'action':'calculate'}])
        reopened.finish_run(session,run,status='cancelled')
        self.assertNotEqual(reopened.start_run(session),run)

    def test_state_store_refuses_existing_business_database(self):
        business = Path(self.temp.name) / 'business.sqlite3'
        with sqlite3.connect(business) as conn:
            conn.execute('CREATE TABLE inspections (id TEXT)')
            conn.execute("INSERT INTO inspections VALUES ('original')")
        before = business.read_bytes()
        with self.assertRaises(ValueError): self.api.SessionStore(business)
        self.assertEqual(business.read_bytes(),before)

    def test_typed_trusted_records_and_foreign_kinds_fail_closed(self):
        batch = ImportBatch({'id':'synthetic','kind':'simulated'},{'assets':[]})
        for kind,payload in [('import_preview',batch),('forecast_model',{'kind':'persistence'}),
                             ('cost_catalog',{'version':'test'})]:
            ident = self.store.register_record(self.session,self.run,kind,payload,target_hash='original')
            record = self.store.load_record(self.session,self.run,ident,kind=kind)
            self.assertEqual(record['kind'],kind)
            with self.assertRaises(ValueError): self.store.load_record(self.session,self.run,ident,kind='assessment')
        with self.assertRaises(ValueError):
            self.store.register_record(self.session,self.run,'untrusted_payload',{},target_hash='original')
        with self.assertRaises(ValueError):
            self.store.save_dataset(self.session,self.run,{'bad':float('nan')},target_hash='original')

    def test_finished_run_cannot_mutate_and_events_are_detached(self):
        payload = {'value':[1]}
        self.store.append_event(self.session,self.run,'step',payload)
        payload['value'].clear()
        self.assertEqual(self.store.events(self.session,self.run)[0]['data'],{'value':[1]})
        self.store.finish_run(self.session,self.run)
        with self.assertRaises(ValueError): self.store.append_event(self.session,self.run,'step',{})
        with self.assertRaises(ValueError): self.store.resume_run(self.session,self.run)
        self.assertEqual(self.store.get_run(self.session,self.run)['status'],'completed')

    def test_active_run_uniqueness_and_invalid_counter_inputs(self):
        with self.assertRaises(ValueError): self.store.start_run(self.session)
        for kwargs in ({'model_calls':-1},{'tool_calls':True},{'tool_calls':1.2}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                self.store.increment_counters(self.session,self.run,**kwargs)
        self.assertEqual(self.store.get_run(self.session,self.run)['tool_calls'],0)

    def test_future_state_schema_is_rejected_without_mutation(self):
        path = Path(self.temp.name) / 'future.sqlite3'
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE mas_meta (version INTEGER NOT NULL)')
            conn.execute('INSERT INTO mas_meta VALUES (2)')
        before = path.read_bytes()
        with self.assertRaises(ValueError): self.api.SessionStore(path)
        self.assertEqual(path.read_bytes(),before)

    def test_durable_counter_overflow_is_rejected_without_loss(self):
        self.store.increment_counters(self.session,self.run,model_calls=2**63-1)
        with self.assertRaises(ValueError):
            self.store.increment_counters(self.session,self.run,model_calls=1)
        self.assertEqual(self.store.get_run(self.session,self.run)['model_calls'],2**63-1)
        with self.assertRaises(ValueError):
            self.store.save_checkpoint(self.session,self.run,{'tool_calls':2**63})

    def test_windows_liveness_probe_never_uses_os_kill(self):
        from unittest.mock import patch
        self.assertTrue(hasattr(self.api,'_windows_process'),'Windows requires a non-terminating liveness probe')
        with patch.object(self.api,'_WINDOWS',True),patch.object(self.api,'_windows_process',return_value=(True,'born')) as probe, \
             patch.object(self.api.os,'kill',side_effect=AssertionError('os.kill is not safe on Windows')):
            self.assertTrue(self.api._alive(42,'born'))
            self.assertFalse(self.api._alive(42,'different-start'))
            self.assertTrue(probe.called)


    def test_concurrent_start_has_exactly_one_owner(self):
        from concurrent.futures import ThreadPoolExecutor
        other = self.api.SessionStore(self.path)
        self.addCleanup(other.close)
        session = self.store.create_session()
        barrier = threading.Barrier(2)
        def start(store):
            barrier.wait()
            try: return store.start_run(session)
            except ValueError: return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start,[self.store,other]))
        self.assertEqual(sum(value is not None for value in results),1)
        run = next(value for value in results if value is not None)
        self.assertEqual(other.get_run(session,run)['status'],'running')

    def test_record_identity_is_idempotent_and_payload_integrity_is_checked(self):
        ident=self.store.register_record(self.session,self.run,'cost_catalog',{'version':'one'},
            target_hash='target',record_id='prepared-catalog')
        self.assertEqual(self.store.register_record(self.session,self.run,'cost_catalog',{'version':'one'},
            target_hash='target',record_id='prepared-catalog'),ident)
        with self.assertRaises(ValueError):
            self.store.register_record(self.session,self.run,'cost_catalog',{'version':'two'},
                target_hash='target',record_id=ident)
        with sqlite3.connect(self.path) as conn:
            conn.execute('UPDATE mas_records SET payload_json=? WHERE id=?',('{"version":"tampered"}',ident))
        with self.assertRaises(ValueError): self.store.load_record(self.session,self.run,ident)


    def test_event_tool_links_cannot_cross_run_or_reference_missing_calls(self):
        other = self.store.create_session()
        other_run = self.store.start_run(other)
        self.store.begin_tool_call(other,other_run,'sql',ToolCall('foreign','echo',{}))
        for ident in ('foreign','missing'):
            with self.subTest(ident=ident),self.assertRaises(ValueError):
                self.store.append_event(self.session,self.run,'detail',{},tool_call_id=ident)
        self.assertEqual(self.store.events(self.session,self.run),[])


    @unittest.skipUnless(sys.platform.startswith('linux'), 'Unreaped process state requires Linux /proc')
    def test_unreaped_zombie_owner_resumes_with_complete_durable_state(self):
        path = Path(self.temp.name) / 'unreaped.sqlite3'
        code = """import os,sys
from services.mas.session_store import SessionStore
s=SessionStore(sys.argv[1]); session=s.create_session(); run=s.start_run(session)
dataset=s.save_dataset(session,run,{'full_rows':[{'value':7}]},target_hash='original-target')
s.save_message(session,run,{'role':'user','content':'keep history'})
s.increment_counters(session,run,model_calls=4,tool_calls=2)
s.save_checkpoint(session,run,{'pending_steps':[{'action':'calculate'}],
    'model_messages':[{'role':'user','content':'keep model history'}],'dataset_ids':[dataset]})
print(session,run,dataset,flush=True); os._exit(0)
"""
        child = subprocess.Popen([sys.executable,'-c',code,str(path)],stdout=subprocess.PIPE,text=True)
        try:
            session,run,dataset = child.stdout.readline().strip().split()
            deadline = time.monotonic() + 5
            state = None
            while time.monotonic() < deadline:
                state = Path(f'/proc/{child.pid}/stat').read_text().rsplit(')',1)[1].split()[0]
                if state == 'Z': break
                time.sleep(.01)
            self.assertEqual(state,'Z','Observe death without reaping the child first')
            with self.api.SessionStore(path) as reopened:
                self.assertEqual(reopened.get_run(session,run)['status'],'interrupted')
                self.assertEqual(reopened.resume_run(session,run),run)
                checkpoint = reopened.load_checkpoint(session,run)
                self.assertEqual((checkpoint['model_calls'],checkpoint['tool_calls']),(4,2))
                self.assertEqual(checkpoint['pending_steps'],[{'action':'calculate'}])
                self.assertEqual(checkpoint['model_messages'],[{'role':'user','content':'keep model history'}])
                self.assertEqual(checkpoint['dataset_ids'],[dataset])
                self.assertEqual(reopened.load_dataset(session,run,dataset),{'full_rows':[{'value':7}]})
                self.assertEqual([m['message'] for m in reopened.history(session)],
                                 [{'role':'user','content':'keep history'}])
                self.assertEqual(reopened.events(session,run),[])
        finally:
            child.wait(timeout=5)
            child.stdout.close()

    def test_linux_owner_probe_preserves_live_unknown_and_pid_reuse_safety(self):
        from unittest.mock import patch
        with patch.object(self.api,'_WINDOWS',False),patch.object(self.api.os,'kill',return_value=None):
            for state,started,expected in [('S','123',True),('R','123',True),('S','124',False),
                                          ('Z','123',False),('X','123',False)]:
                stat='42 (worker with spaces) '+ ' '.join([state]+['0']*18+[started])
                with self.subTest(state=state,started=started),patch.object(Path,'read_text',return_value=stat):
                    self.assertEqual(self.api._alive(42,'123'),expected)
            for problem in (PermissionError(),FileNotFoundError()):
                with self.subTest(problem=type(problem).__name__),patch.object(Path,'read_text',side_effect=problem):
                    self.assertTrue(self.api._alive(42,'123'))
            with patch.object(Path,'read_text',return_value='incomplete metadata'):
                self.assertTrue(self.api._alive(42,'123'))
            with patch.object(self.api.os,'kill',side_effect=PermissionError()):
                self.assertTrue(self.api._alive(42,'123'))



class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.api = module(self,'services.mas.tool_registry')
        store_api = module(self,'services.mas.session_store')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'mas_state.sqlite3'
        self.store = store_api.SessionStore(self.path)
        self.addCleanup(self.store.close)
        self.session = self.store.create_session()
        self.run = self.store.start_run(self.session)
        self.context = self.api.ToolContext(self.session,self.run,None,None,self.store,
                                            Path(self.temp.name),threading.Event())
        self.registry = self.api.ToolRegistry()
        self.executions = []
        self.schema = {'type':'object','properties':{'value':{'type':'integer'}},
                       'required':['value'],'additionalProperties':False}
        def handler(args,context):
            self.executions.append(args['value'])
            return ToolResult(True,{'value':args['value'],'call_id':context.tool_call_id})
        self.registry.register('echo',self.schema,{'sql'},handler)

    def call(self,ident='one',name='echo',args=None,role='sql',context=None):
        return self.registry.invoke(role,ToolCall(ident,name,{'value':7} if args is None else args),context or self.context)

    def test_unknown_tool_role_missing_extra_and_wrong_type_never_execute(self):
        cases = [('a','unknown',{'value':1},'sql'),('b','echo',{'value':1},'leader'),
                 ('c','echo',{},'sql'),('d','echo',{'value':True},'sql'),
                 ('e','echo',{'value':1,'sql':'DROP TABLE x'},'sql'),
                 ('f','echo',{'value':1},'reasoning'),('g','echo',{'value':1},'invented')]
        for ident,name,args,role in cases:
            with self.subTest(ident=ident): self.assertFalse(self.call(ident,name,args,role).ok)
        self.assertEqual(self.executions,[])
        self.assertEqual(self.registry.schemas('reasoning'),[])
        self.assertEqual(self.registry.schemas('invented'),[])

    def test_valid_call_pair_result_counter_and_immutable_replay(self):
        result = self.call()
        self.assertEqual(result.data,{'value':7,'call_id':'one'})
        result.data['value'] = 999
        replay = self.call()
        self.assertEqual(replay.data['value'],7)
        self.assertEqual(self.executions,[7])
        self.assertFalse(self.call(args={'value':8}).ok)
        events = self.store.events(self.session,self.run)
        self.assertEqual([e['kind'] for e in events],['tool_call','tool_result'])
        self.assertEqual([e['tool_call_id'] for e in events],['one','one'])
        self.assertEqual(events[0]['data']['call']['arguments'],{'value':7})
        self.assertEqual(events[1]['data']['result']['data']['value'],7)
        self.assertEqual(self.store.get_run(self.session,self.run)['tool_calls'],1)

    def test_schema_and_argument_mutations_do_not_change_registration_or_audit(self):
        self.schema['properties']['value']['type'] = 'string'
        schemas = self.registry.schemas('sql')
        schemas[0]['function']['parameters']['properties'].clear()
        self.assertTrue(self.call().ok)
        args = {'value':3}
        def mutate(arguments,context):
            arguments['value'] = 999
            return ToolResult(True,{'done':True})
        self.registry.register('mutate',self.registry.schemas('sql')[0]['function']['parameters'],{'sql'},mutate)
        self.assertTrue(self.call('mutation','mutate',args).ok)
        self.assertEqual(args,{'value':3})
        self.assertEqual(self.store.events(self.session,self.run)[2]['data']['call']['arguments'],{'value':3})

    def test_cancel_and_handler_failure_are_safe_paired_results(self):
        def explode(arguments,context):
            raise RuntimeError('secret-config-password-do-not-echo')
        self.registry.register('explode',self.schema,{'sql'},explode)
        result = self.call('bad','explode')
        self.assertFalse(result.ok)
        self.assertNotIn('secret-config',json.dumps(result.__dict__))
        self.assertNotIn('secret-config',json.dumps(self.store.events(self.session,self.run)))
        self.context.cancel_event.set()
        self.assertEqual(self.call('cancelled').error,'cancelled')
        self.assertEqual(self.executions,[])
        self.assertEqual(len(self.store.events(self.session,self.run)),4)

    def test_invalid_registration_and_foreign_context_fail_closed(self):
        for name,schema,roles in [('echo',self.schema,{'sql'}),('execute sql',self.schema,{'sql'}),
            ('reason',self.schema,{'reasoning'}),('other',self.schema,{'unknown'}),
            ('bad_schema',{'type':'object','patternProperties':{}},{'sql'})]:
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.registry.register(name,schema,roles,lambda a,c:ToolResult(True))
        other = self.store.create_session()
        foreign = replace(self.context,session_id=other)
        self.assertFalse(self.call(context=foreign).ok)
        self.assertEqual(self.executions,[])

    def test_script_model_cannot_override_registry_permissions(self):
        from services.mas.contracts import ModelReply
        class ScriptModel:
            def reply(self,role,messages,tools):
                return ModelReply(None,[ToolCall('script','echo',{'value':1})],{},'script',{})
        reply = ScriptModel().reply('reasoning',[],self.registry.schemas('reasoning'))
        result = self.registry.invoke('reasoning',reply.tool_calls[0],self.context)
        self.assertFalse(result.ok)
        self.assertEqual(self.executions,[])

    def test_pending_call_after_reopen_never_replays_automatically(self):
        self.assertEqual(self.store.begin_tool_call(self.session,self.run,'sql',ToolCall('pending','echo',{'value':7}))['state'],'started')
        self.store.close()
        store_api = module(self,'services.mas.session_store')
        reopened = store_api.SessionStore(self.path)
        self.addCleanup(reopened.close)
        reopened.resume_run(self.session,self.run)
        context = replace(self.context,sessions=reopened)
        result = self.call('pending',context=context)
        self.assertEqual(result.error,'tool_call_incomplete')
        self.assertEqual(self.executions,[])
        self.assertEqual(reopened.get_run(self.session,self.run)['tool_calls'],1)

    def test_tool_snapshot_keeps_call_link_and_rejects_nonexistent_call(self):
        self.call()
        ident = self.store.save_dataset(self.session,self.run,{'rows':[]},target_hash='target',tool_call_id='one')
        self.assertEqual(self.store.load_record(self.session,self.run,ident)['tool_call_id'],'one')
        with self.assertRaises(ValueError):
            self.store.save_dataset(self.session,self.run,{},target_hash='target',tool_call_id='missing')

    def test_completed_replay_still_obeys_current_registry_roles(self):
        self.assertTrue(self.call().ok)
        restricted=self.api.ToolRegistry()
        restricted.register('echo',self.schema,{'analysis'},lambda a,c:ToolResult(True))
        result=restricted.invoke('sql',ToolCall('one','echo',{'value':7}),self.context)
        self.assertFalse(result.ok)
        self.assertEqual(result.error,'role_not_allowed')



class BusinessToolsTests(unittest.TestCase):
    def setUp(self):
        self.api = module(self,'services.mas.business_tools')
        registry_api = module(self,'services.mas.tool_registry')
        store_api = module(self,'services.mas.session_store')
        from services.infra.repository import InfraRepository
        from services.storage import LocalStorage
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'business.sqlite3'
        self.storage = LocalStorage(self.path)
        self.addCleanup(self.storage.close)
        self.repo = InfraRepository(self.path)
        self.repo.migrate()
        self.state_path = Path(self.temp.name) / 'mas_state.sqlite3'
        self.sessions = store_api.SessionStore(self.state_path)
        self.addCleanup(self.sessions.close)
        self.session = self.sessions.create_session()
        self.run = self.sessions.start_run(self.session)
        self.context = registry_api.ToolContext(self.session,self.run,self.repo,self.storage,
            self.sessions,Path(self.temp.name)/'artifacts',threading.Event())
        self.registry = registry_api.ToolRegistry()
        self.api.register_business_tools(self.registry)
        self.n = 0

    def invoke(self,name,args=None,role=None,context=None):
        self.n += 1
        if role is None: role = 'sql' if name in ('describe_data','query_data','query_legacy') else 'leader'
        return self.registry.invoke(role,ToolCall(f'call-{self.n}',name,args or {}),context or self.context)

    def dump(self):
        with sqlite3.connect(self.path) as conn: return '\n'.join(conn.iterdump())

    def many_rows(self,n=10003):
        batch = ImportBatch({'id':'synthetic','kind':'simulated'}, {
            'assets':[{'id':'r','asset_type':'road','name':'Synthetic road'}],
            'components':[{'id':'c','asset_id':'r','component_type':'pavement','name':'Synthetic pavement'}],
            'inspections':[{'id':'i','asset_id':'r','component_id':'c','source_record_id':'i',
                'observed_at':'2025-01-01T00:00:00+00:00','recorded_at':'2025-01-02T00:00:00+00:00','method':'manual'}],
            'observations':[{'id':f'o{i:06}','inspection_id':'i','metric_code':'iri' if i%2==0 else 'other',
                'value':i,'unit':'m/km','quality_flag':'valid'} for i in range(n)]})
        self.repo.apply_import(batch,operation_id='seed',expected_hash=self.repo.snapshot_hash())

    def physical(self):
        from infra_maintenance_fixtures import load_physical
        load_physical(self.repo)

    def registered(self,kind,payload):
        return self.sessions.register_record(self.session,self.run,kind,payload,target_hash=self.repo.snapshot_hash())

    def test_core_and_extended_role_schemas_are_explicit(self):
        query = {'describe_data','query_data','query_legacy'}
        domain = {'list_maintenance_plans','assess_condition','predict_condition','propose_maintenance'}
        names = lambda role: {t['function']['name'] for t in self.registry.schemas(role)}
        self.assertEqual(names('sql'),query)
        self.assertEqual(names('leader'),domain)
        self.assertEqual(names('analysis'),set())
        self.assertEqual(names('reasoning'),set())
        extended = module(self,'services.mas.tool_registry').ToolRegistry()
        self.api.register_business_tools(extended,phase='extended')
        self.assertEqual({t['function']['name'] for t in extended.schemas('analysis')},domain | {'search_knowledge'})
        self.assertEqual({t['function']['name'] for t in extended.schemas('leader')},{'search_knowledge'})
        self.assertNotIn('execute_confirmed',names('sql')|names('leader'))

    def test_full_dataset_beyond_repository_cap_survives_reopen(self):
        self.many_rows()
        before = self.dump()
        target = self.repo.snapshot_hash()
        result = self.invoke('query_data',{'entity':'observations','limit':2})
        self.assertTrue(result.ok,result.error)
        data = result.data
        self.assertEqual((data['total_count'],data['returned_count']),(10003,2))
        self.assertEqual(data['source_counts'],{'simulated':10003})
        self.assertEqual(data['statistics']['value']['sum'],sum(range(10003)))
        self.assertNotIn('full_rows',data)
        record = self.sessions.load_record(self.session,self.run,data['dataset_id'],kind='dataset')
        self.assertEqual(record['target_hash'],target)
        self.assertEqual(record['tool_call_id'],'call-1')
        self.assertEqual(len(record['payload']['full_rows']),10003)
        self.assertEqual(record['payload']['snapshot']['content_hash'],data['content_hash'])
        self.sessions.close()
        reopened = module(self,'services.mas.session_store').SessionStore(self.state_path)
        self.addCleanup(reopened.close)
        restored = reopened.load_dataset(self.session,self.run,data['dataset_id'])
        self.assertEqual(restored['full_rows'][-1]['value'],10002)
        self.assertEqual(self.dump(),before)

    def test_filtered_grouped_statistics_and_hash_cover_whole_scope(self):
        self.many_rows()
        args = {'entity':'observations','filters':{'value':{'gte':100}},'group_by':['metric_code'],
                'aggregates':{'n':{'function':'count','field':'*'},'total':{'function':'sum','field':'value'}},'limit':1}
        first = self.invoke('query_data',args)
        second = self.invoke('query_data',dict(args,limit=100))
        self.assertTrue(first.ok,first.error)
        self.assertTrue(second.ok,second.error)
        self.assertEqual(first.data['total_count'],9903)
        self.assertEqual(first.data['returned_count'],1)
        self.assertEqual(first.data['content_hash'],second.data['content_hash'])
        self.assertEqual(first.data['source_counts'],{'simulated':9903})
        self.assertEqual(sum(row['n'] for row in second.data['rows']),9903)
        self.assertEqual(sum(row['total'] for row in second.data['rows']),sum(range(100,10003)))
        restored = self.sessions.load_dataset(self.session,self.run,first.data['dataset_id'])
        self.assertEqual(len(restored['full_rows']),9903)
        self.assertEqual(restored['query']['aggregates'],args['aggregates'])
        self.assertEqual(first.data['statistics']['value']['sum'],sum(range(100,10003)))

    def test_describe_and_query_routes_exclude_settings_and_arbitrary_sql_python(self):
        self.storage.set_setting('api_key','synthetic-secret-not-a-real-key')
        before = self.dump()
        described = self.invoke('describe_data')
        self.assertTrue(described.ok,described.error)
        self.assertNotIn('synthetic-secret',json.dumps(described.data))
        self.assertNotIn('settings',described.data['entities'])
        for name,args in [('query_data',{'entity':'settings'}),('query_data',{'entity':'observations','sql':'SELECT 1'}),
            ('query_data',{'entity':'observations','filters':{'value OR 1=1':0}}),
            ('query_data',{'entity':'observations','python':'print(1)'}),
            ('query_legacy',{'entity':'settings'}),('query_legacy',{'entity':'ai_analyses'}),
            ('query_legacy',{'entity':'inspections','filters':{'created_at':{'sql':'1=1'}}})]:
            with self.subTest(name=name,args=args): self.assertFalse(self.invoke(name,args).ok)
        self.assertEqual(self.dump(),before)

    def test_legacy_query_uses_full_filtered_statistics_and_complete_rows(self):
        for n in range(103):
            self.storage.save_inspection({'id':f'legacy-{n}','severity_score':n,'severity_level':'高'})
        before = self.dump()
        result = self.invoke('query_legacy',{'entity':'inspections','filters':{'status':'new'},'limit':3})
        self.assertTrue(result.ok,result.error)
        self.assertEqual((result.data['total_count'],result.data['returned_count']),(103,3))
        self.assertEqual(result.data['statistics']['severity_score']['sum'],sum(range(103)))
        self.assertEqual(result.data['source_counts'],{'legacy':103})
        stored = self.sessions.load_dataset(self.session,self.run,result.data['dataset_id'])
        self.assertEqual(len(stored['full_rows']),103)
        self.assertNotIn('settings',json.dumps(result.data))
        self.assertEqual(self.dump(),before)

    def test_legacy_plan_retains_all_linked_rows_and_original_target(self):
        self.storage.set_setting('monthly_budget',1000000)
        for n in range(105):
            self.storage.save_inspection({'id':f'legacy-{n}','severity_score':80,'severity_level':'高'})
        self.storage.save_inspection({'id':'old','severity_level':'高','created_at':'2000-01-01 00:00:00'})
        before = self.dump()
        target = self.storage.decision_snapshot()['target_hash']
        result = self.invoke('list_maintenance_plans')
        self.assertTrue(result.ok,result.error)
        plan = result.data['plans'][0]
        self.assertEqual(plan['linked_inspection_count'],105)
        record = self.sessions.load_record(self.session,self.run,plan['record_id'],kind='legacy_plan')
        self.assertEqual(record['target_hash'],target)
        self.assertEqual(len(record['payload']['inspections']),105)
        self.assertEqual(set(record['payload']['plan']['linked_inspection_ids']),{f'legacy-{n}' for n in range(105)})
        self.assertEqual(self.dump(),before)
        self.storage.set_setting('monthly_budget',999999)
        self.assertEqual(self.sessions.load_record(self.session,self.run,plan['record_id'])['target_hash'],target)

    def test_legacy_only_listing_does_not_migrate(self):
        from services.storage import LocalStorage
        from services.infra.repository import InfraRepository
        legacy_path = Path(self.temp.name)/'legacy-only.sqlite3'
        legacy = LocalStorage(legacy_path)
        self.addCleanup(legacy.close)
        legacy.save_inspection({'id':'one','severity_level':'高'})
        context = replace(self.context,repo=InfraRepository(legacy_path),legacy_storage=legacy)
        with sqlite3.connect(legacy_path) as conn: before='\n'.join(conn.iterdump())
        result = self.invoke('list_maintenance_plans',context=context)
        self.assertTrue(result.ok,result.error)
        self.assertTrue(result.data['needs_migration'])
        record = self.sessions.load_record(self.session,self.run,result.data['plans'][0]['record_id'])
        self.assertTrue(record['payload']['needs_migration'])
        with sqlite3.connect(legacy_path) as conn: self.assertEqual('\n'.join(conn.iterdump()),before)

    def test_assessment_prediction_proposal_are_registered_complete_and_read_only(self):
        from services.infra.prediction import fit_model
        from infra_maintenance_fixtures import AS_OF,catalog
        self.physical()
        before = self.dump()
        target = self.repo.snapshot_hash()
        model_id = self.registered('forecast_model',fit_model([],kind='persistence'))
        catalog_id = self.registered('cost_catalog',catalog())
        assessment = self.invoke('assess_condition',{'component_id':'c','as_of':AS_OF,
            'standard_id':'JTG 5210-2018','metrics':['PCI','RQI']})
        self.assertTrue(assessment.ok,assessment.error)
        a = self.sessions.load_record(self.session,self.run,assessment.data['record_id'],kind='assessment')
        self.assertEqual(a['payload']['status'],'complete')
        self.assertGreater(len(a['payload']['input_snapshot']['observations']),40)
        self.assertNotIn('input_snapshot',assessment.data)
        self.assertNotIn('terms',assessment.data['metrics']['PCI'])
        forecast = self.invoke('predict_condition',{'component_id':'c','origin_time':AS_OF,
            'horizon_months':12,'model_id':model_id})
        self.assertTrue(forecast.ok,forecast.error)
        f = self.sessions.load_record(self.session,self.run,forecast.data['record_id'],kind='forecast')
        self.assertTrue(f['payload']['input_snapshot'])
        self.assertEqual(f['payload']['model_metadata'],fit_model([],kind='persistence'))
        proposal = self.invoke('propose_maintenance',{'assessment_ids':[a['id']],
            'forecast_ids':[f['id']],'catalog_id':catalog_id,'budget':2000})
        self.assertTrue(proposal.ok,proposal.error)
        candidate = self.sessions.load_record(self.session,self.run,proposal.data['candidates'][0]['record_id'],kind='maintenance_candidate')
        self.assertEqual(candidate['payload']['candidate']['cost'],1020)
        self.assertEqual(candidate['payload']['assessments'],[a['payload']])
        self.assertEqual(candidate['payload']['forecasts'],[f['payload']])
        for record in (a,f,candidate): self.assertEqual(record['target_hash'],target)
        self.assertEqual(self.dump(),before)

    def test_models_cannot_fabricate_result_batches_models_or_catalogs(self):
        before = self.dump()
        for name,args in [('propose_maintenance',{'assessments':[{'id':'forged'}],'budget':1,'cost_catalog':{}}),
            ('predict_condition',{'component_id':'c','origin_time':'2025-01-01T00:00:00Z','horizon_months':12,'model':{}}),
            ('import_batch',{'batch':{}}),('execute_confirmed',{'command':'save_analysis','payload':{}})]:
            with self.subTest(name=name): self.assertFalse(self.invoke(name,args).ok)
        self.assertEqual(self.dump(),before)

    def test_foreign_registered_model_reference_never_enters_domain_calculation(self):
        from services.infra.prediction import fit_model
        from infra_maintenance_fixtures import AS_OF
        self.physical()
        other = self.sessions.create_session()
        other_run = self.sessions.start_run(other)
        ident = self.sessions.register_record(other,other_run,'forecast_model',fit_model([],kind='persistence'),target_hash=self.repo.snapshot_hash())
        before = self.dump()
        result = self.invoke('predict_condition',{'component_id':'c','origin_time':AS_OF,'horizon_months':12,'model_id':ident})
        self.assertFalse(result.ok)
        self.assertEqual(self.dump(),before)

    def test_domain_target_and_inputs_remain_on_the_same_read_snapshot(self):
        from unittest.mock import patch
        from services.infra.assessment import assess_condition
        from infra_maintenance_fixtures import AS_OF
        self.physical()
        before = self.repo.snapshot_hash()
        def changing_live_business(frozen_repo,*args,**kwargs):
            self.assertNotEqual(frozen_repo.db_path.resolve(),self.repo.db_path.resolve())
            self.storage.set_setting('risk_threshold',13)
            return assess_condition(frozen_repo,*args,**kwargs)
        with patch.object(self.api,'assess_condition',side_effect=changing_live_business):
            result=self.invoke('assess_condition',{'component_id':'c','as_of':AS_OF,'standard_id':'JTG 5210-2018','metrics':['RQI']})
        self.assertTrue(result.ok,result.error)
        record=self.sessions.load_record(self.session,self.run,result.data['record_id'])
        self.assertEqual(record['target_hash'],before)
        self.assertNotEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(record['payload']['status'],'complete')

    def test_proposal_rejects_incompatible_original_target_hashes(self):
        from infra_maintenance_fixtures import AS_OF,catalog
        self.physical()
        args={'component_id':'c','as_of':AS_OF,'standard_id':'JTG 5210-2018','metrics':['PCI']}
        first=self.invoke('assess_condition',args)
        self.storage.set_setting('risk_threshold',17)
        second=self.invoke('assess_condition',args)
        catalog_id=self.registered('cost_catalog',catalog())
        result=self.invoke('propose_maintenance',{'assessment_ids':[first.data['record_id'],second.data['record_id']],
            'forecast_ids':[],'catalog_id':catalog_id,'budget':2000})
        self.assertFalse(result.ok)

    def test_model_preview_does_not_expand_nested_full_source_payloads(self):
        self.repo.apply_import(ImportBatch({'id':'trace','kind':'simulated',
            'units_description':json.dumps({'records':[{'secret_trace_marker':str(n)} for n in range(1005)]})},
            {'assets':[{'id':'trace-road','asset_type':'road','name':'Trace test'}]}),
            operation_id='trace',expected_hash=self.repo.snapshot_hash())
        result=self.invoke('query_data',{'entity':'sources','limit':1})
        self.assertTrue(result.ok,result.error)
        self.assertNotIn('secret_trace_marker',json.dumps(result.data))
        stored=self.sessions.load_dataset(self.session,self.run,result.data['dataset_id'])
        self.assertEqual(len(json.loads(stored['full_rows'][0]['units_description'])['records']),1005)
        self.assertEqual(result.data['rows'][0]['units_description']['kind'],'stored_json')

    def test_zero_preview_and_empty_filters_keep_full_metadata(self):
        self.many_rows(7)
        zero=self.invoke('query_data',{'entity':'observations','limit':0})
        self.assertTrue(zero.ok,zero.error)
        self.assertEqual((zero.data['rows'],zero.data['total_count'],zero.data['returned_count']),([],7,0))
        self.assertEqual(zero.data['statistics']['value']['sum'],21)
        empty=self.invoke('query_data',{'entity':'observations','filters':{'value':{'gt':999}}})
        self.assertTrue(empty.ok,empty.error)
        self.assertEqual(empty.data['total_count'],0)
        self.assertEqual(empty.data['source_counts'],{})
        self.assertIsNone(empty.data['statistics']['value']['mean'])

    def test_query_hash_mismatch_never_registers_dataset(self):
        from unittest.mock import patch
        from services.infra.repository import InfraRepository
        self.many_rows(3)
        original=InfraRepository.query
        def invalid_digest(repo,spec):
            return replace(original(repo,spec),content_hash='0'*64)
        with patch.object(InfraRepository,'query',invalid_digest):
            result=self.invoke('query_data',{'entity':'observations','group_by':['metric_code'],
                'aggregates':{'n':{'function':'count','field':'*'}}})
        self.assertFalse(result.ok)
        with sqlite3.connect(self.state_path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM mas_records').fetchone()[0],0)

    def test_all_aggregate_groups_above_repository_cap_restore_in_query_order(self):
        self.many_rows()
        result=self.invoke('query_data',{'entity':'observations','group_by':['id'],
            'aggregates':{'n':{'function':'count','field':'*'}},'order_by':['-id'],'limit':1})
        self.assertTrue(result.ok,result.error)
        restored=self.sessions.load_dataset(self.session,self.run,result.data['dataset_id'])
        self.assertTrue('result_rows' in restored,'Restoration must include uncapped aggregate output')
        self.assertEqual(len(restored['result_rows']),10003)
        self.assertEqual(restored['result_rows'][0],{'id':'o010002','n':1})
        self.assertEqual(restored['result_rows'][-1],{'id':'o000000','n':1})
        self.assertEqual(result.data['result_count'],10003)
        self.assertNotIn('result_rows',result.data)

    def test_query_data_integral_float_limit_matches_integer_and_preserves_raw_call(self):
        self.many_rows(5)
        before=self.dump()
        results=[self.invoke('query_data',{'entity':'observations','limit':limit}) for limit in (1,1.0)]
        for result in results: self.assertTrue(result.ok,result.error)
        for key in ('rows','total_count','result_count','returned_count','content_hash','source_counts','statistics','filters'):
            self.assertEqual(results[0].data[key],results[1].data[key])
        snapshots=[self.sessions.load_dataset(self.session,self.run,r.data['dataset_id']) for r in results]
        self.assertEqual(snapshots[0]['full_rows'],snapshots[1]['full_rows'])
        self.assertEqual(len(snapshots[1]['full_rows']),5)
        self.assertEqual(snapshots[0]['result_rows'],snapshots[1]['result_rows'])
        self.assertIs(type(snapshots[1]['query']['limit']),int)
        calls=[e['data']['call'] for e in self.sessions.events(self.session,self.run) if e['kind']=='tool_call']
        self.assertIs(type(calls[0]['arguments']['limit']),int)
        self.assertIs(type(calls[1]['arguments']['limit']),float)
        self.assertEqual(calls[1]['arguments']['limit'],1.0)
        self.assertEqual(self.dump(),before)

    def test_query_legacy_integral_float_limit_matches_integer_and_preserves_raw_call(self):
        for n in range(5): self.storage.save_inspection({'id':f'legacy-{n}','severity_score':n})
        before=self.dump()
        results=[self.invoke('query_legacy',{'entity':'inspections','limit':limit}) for limit in (1,1.0)]
        for result in results: self.assertTrue(result.ok,result.error)
        for key in ('rows','total_count','result_count','returned_count','content_hash','source_counts','statistics','filters'):
            self.assertEqual(results[0].data[key],results[1].data[key])
        snapshots=[self.sessions.load_dataset(self.session,self.run,r.data['dataset_id']) for r in results]
        self.assertEqual(snapshots[0]['full_rows'],snapshots[1]['full_rows'])
        self.assertEqual(len(snapshots[1]['full_rows']),5)
        self.assertEqual(snapshots[0]['result_rows'],snapshots[1]['result_rows'])
        self.assertIs(type(snapshots[1]['query']['limit']),int)
        calls=[e['data']['call'] for e in self.sessions.events(self.session,self.run) if e['kind']=='tool_call']
        self.assertIs(type(calls[0]['arguments']['limit']),int)
        self.assertIs(type(calls[1]['arguments']['limit']),float)
        self.assertEqual(calls[1]['arguments']['limit'],1.0)
        self.assertEqual(self.dump(),before)

    def test_prediction_integral_float_horizon_matches_integer_and_preserves_raw_call(self):
        from services.infra.prediction import fit_model
        from infra_maintenance_fixtures import AS_OF
        self.physical()
        model_id=self.registered('forecast_model',fit_model([],kind='persistence'))
        before=self.dump()
        results=[self.invoke('predict_condition',{'component_id':'c','origin_time':AS_OF,
            'horizon_months':horizon,'model_id':model_id}) for horizon in (12,12.0)]
        for result in results: self.assertTrue(result.ok,result.error)
        self.assertEqual({k:v for k,v in results[0].data.items() if k!='record_id'},
                         {k:v for k,v in results[1].data.items() if k!='record_id'})
        records=[self.sessions.load_record(self.session,self.run,r.data['record_id'],kind='forecast') for r in results]
        self.assertEqual(records[0]['payload'],records[1]['payload'])
        self.assertTrue(records[1]['payload']['input_snapshot'])
        self.assertIs(type(records[1]['payload']['horizon_months']),int)
        calls=[e['data']['call'] for e in self.sessions.events(self.session,self.run) if e['kind']=='tool_call']
        self.assertIs(type(calls[0]['arguments']['horizon_months']),int)
        self.assertIs(type(calls[1]['arguments']['horizon_months']),float)
        self.assertEqual(calls[1]['arguments']['horizon_months'],12.0)
        self.assertEqual(self.dump(),before)

    def test_fractional_boolean_and_out_of_range_adapter_numbers_never_execute(self):
        from unittest.mock import patch
        before=self.dump()
        with patch.object(self.api,'_frozen_repository') as frozen, \
             patch.object(self.storage,'_decision_snapshot') as legacy,patch.object(self.api,'_load') as load:
            for name,entity in [('query_data','observations'),('query_legacy','inspections')]:
                for value in (1.5,True,False,-1,-1.0,101,101.0):
                    with self.subTest(name=name,value=value):
                        result=self.invoke(name,{'entity':entity,'limit':value})
                        self.assertFalse(result.ok)
                        self.assertEqual(result.error,'invalid_tool_arguments')
            for value in (12.5,True,False,0,11,11.0,13,13.0):
                with self.subTest(name='predict_condition',value=value):
                    result=self.invoke('predict_condition',{'component_id':'c','origin_time':'2025-01-01T00:00:00Z',
                        'horizon_months':value,'model_id':'unused-model'})
                    self.assertFalse(result.ok)
                    self.assertEqual(result.error,'invalid_tool_arguments')
            frozen.assert_not_called(); legacy.assert_not_called(); load.assert_not_called()
        self.assertEqual(self.dump(),before)
