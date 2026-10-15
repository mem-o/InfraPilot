"""Three-role reasoning/review/native-tool loop, offline models and temp SQLite."""
import importlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from services.mas.contracts import ModelReply, ToolCall
from services.mas.session_store import SessionStore
from services.infra.repository import InfraRepository
from services.storage import LocalStorage
from infra_maintenance_fixtures import load_physical, AS_OF

ROOT = Path(__file__).resolve().parents[1]


def api(test):
    test.assertIsNotNone(importlib.util.find_spec('services.mas.orchestrator'), 'T12 orchestration missing')
    return importlib.import_module('services.mas.orchestrator')


def proposal(member='sql', tool='query_data', arguments=None, next_action='continue'):
    return dict(title='Read component evidence', member=member, tool_name=tool,
                arguments={'entity':'components'} if arguments is None else arguments,
                expected_result='Evidence for the next step', rationale_summary='Use registered evidence', next_action=next_action)


def reply(content=None, calls=()):
    calls = list(calls)
    raw = {'role':'assistant','content':json.dumps(content) if isinstance(content, dict) else content}
    if calls:
        raw['tool_calls'] = [{'id':c.id,'type':'function','function':{'name':c.name,
                            'arguments':json.dumps(c.arguments, separators=(',',':'))}} for c in calls]
    return ModelReply(raw['content'], calls, {'total_tokens':7}, 'scripted-offline', raw)


class Script:
    def __init__(self, steps): self.steps = list(steps); self.seen = []
    def reply(self, role, messages, tools):
        self.seen.append((role, json.loads(json.dumps(messages)), tools))
        step = self.steps.pop(0)
        if callable(step): return step(role, messages, tools)
        expected, result = step
        assert role == expected, (role, expected)
        return result


def review(accepted=True, confidence=.9):
    return ('leader', reply(dict(accepted=accepted, confidence=confidence, feedback='Check evidence')))


def end():
    return [('reasoning', reply(proposal('leader','',{},'final_answer'))), review(), ('leader',reply('Finished from observed evidence.'))]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.storage=LocalStorage(self.path/'business.db'); self.addCleanup(self.storage.close)
        self.repo=InfraRepository(self.storage.db_path); self.repo.migrate(); load_physical(self.repo)
        self.state=SessionStore(self.path/'assistant.db'); self.addCleanup(self.state.close)
        self.session=self.state.create_session()

    def service(self, model, **kw):
        return api(self).MASService(model, self.state, self.repo, self.storage, self.path/'outputs', **kw)

    def test_real_query_then_dependent_assessment_and_raw_native_pairs(self):
        q = ToolCall('native-query-17','query_data',{'entity':'components','limit':1})
        assessment = {'component_id':'c','as_of':AS_OF,'standard_id':'JTG 5210-2018','metrics':['RQI']}
        a = ToolCall('native-assessment-91','assess_condition',assessment)
        def dependent(role, messages, tools):
            self.assertEqual(role, 'reasoning'); self.assertEqual(tools, [])
            self.assertIn('native-query-17', json.dumps(messages))
            self.assertIn('dataset_id', json.dumps(messages))
            observed = [json.loads(m['content']) for m in messages if m['role']=='user' and '"event":"observation"' in m.get('content','')][-1]
            self.assertEqual(observed['result']['data']['rows'][0]['id'],'c')
            return reply(proposal('leader','assess_condition',assessment))
        model=Script([('reasoning',reply(proposal(arguments=q.arguments))),review(),('sql',reply(None,[q])),
                      dependent,review(),('leader',reply(None,[a]))] + end())
        before=self.repo.snapshot_hash(); result=self.service(model).run(self.session,'Read components and assess the first')
        self.assertEqual(result.status,'completed'); self.assertEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(result.usage['model_calls'],9); self.assertEqual(result.usage['tool_calls'],2)
        history=[x['message'] for x in self.state.history(self.session)]
        self.assertIn(reply(None,[q]).raw_message, history); self.assertIn(reply(None,[a]).raw_message,history)
        self.assertEqual([m['tool_call_id'] for m in history if m['role']=='tool'],[q.id,a.id])
        self.assertEqual({r for r,_,_ in model.seen},{'reasoning','leader','sql'})
        for role,_,tools in model.seen:
            if role=='reasoning': self.assertEqual(tools,[])

    def test_low_score_replan_and_failed_tool_repair(self):
        bad=ToolCall('bad','query_data',{'entity':'components','filters':{'missing':'x'}})
        good=ToolCall('good','query_data',{'entity':'components'})
        model=Script([('reasoning',reply(proposal())),review(confidence=.7),
                      ('reasoning',reply(proposal(arguments=bad.arguments))),review(),('sql',reply(None,[bad])),
                      ('reasoning',reply(proposal())),review(),('sql',reply(None,[good]))] + end())
        result=self.service(model).run(self.session,'Read evidence')
        self.assertEqual(result.status,'completed'); self.assertEqual(result.usage['tool_calls'],2)
        self.assertTrue(any(e['kind']=='replan' for e in self.state.events(self.session,result.run_id)))

    def test_clarification_resume_keeps_original_run_and_counters(self):
        model=Script([('reasoning',reply(proposal('leader','',{},'ask_user'))),review(),('leader',reply('Which component?'))] + end())
        service=self.service(model)
        first=service.run(self.session,'Assess it'); self.assertEqual(first.status,'needs_input')
        second=service.run(self.session,'Component c')
        self.assertEqual(second.run_id,first.run_id); self.assertEqual(second.status,'completed')
        self.assertEqual(second.usage['model_calls'],6)

    def test_budget_cancel_model_failure_and_running_concurrency(self):
        model=Script([('reasoning',reply(proposal()))])
        result=self.service(model,max_model_calls=1).run(self.session,'Read')
        self.assertEqual(result.status,'failed'); self.assertIn('budget',result.message)
        self.assertEqual(result.usage['model_calls'],1)
        cancelled=threading.Event(); cancelled.set()
        result=self.service(Script([])).run(self.session,'Read',cancel_event=cancelled)
        self.assertEqual(result.status,'cancelled'); self.assertEqual(result.usage['model_calls'],0)
        def failure(*_): raise RuntimeError('private exception data')
        result=self.service(Script([failure])).run(self.session,'Read')
        self.assertEqual(result.status,'failed'); self.assertEqual(result.usage['model_calls'],1)
        self.assertNotIn('private exception',result.message)
        entered=threading.Event(); release=threading.Event(); results=[]
        def blocked(*_): entered.set(); release.wait(5); return reply(proposal('leader','',{},'final_answer'))
        service=self.service(Script([blocked,review(),('leader',reply('done'))]))
        thread=threading.Thread(target=lambda:results.append(service.run(self.session,'Run'))); thread.start()
        self.assertTrue(entered.wait(3))
        second=SessionStore(self.path/'assistant.db'); self.addCleanup(second.close)
        other=api(self).MASService(Script([]),second,self.repo,self.storage,self.path/'outputs')
        try:
            self.assertEqual(other.run(self.session,'Race').status,'failed')
            self.assertEqual(service.run(self.session,'Same store race').status,'failed')
        finally: release.set(); thread.join(5)
        self.assertEqual(results[0].status,'completed')

    def test_step_replan_and_cross_clarification_model_budgets(self):
        call=ToolCall('limited','query_data',{'entity':'components'})
        result=self.service(Script([('reasoning',reply(proposal())),review(),('sql',reply(None,[call]))]),max_steps=1).run(self.session,'Read')
        self.assertEqual(result.status,'failed');self.assertIn('Step budget',result.message)
        self.assertEqual(result.usage['steps'],1);self.assertEqual(result.usage['tool_calls'],1)
        self.assertEqual(len(self.state.load_checkpoint(self.session,result.run_id)['dataset_ids']),1)
        rejections=[]
        for _ in range(3):rejections += [('reasoning',reply(proposal())),review(confidence=.1)]
        result=self.service(Script(rejections)).run(self.session,'Read')
        self.assertEqual(result.status,'failed');self.assertIn('Replan budget',result.message)
        self.assertEqual(result.usage['model_calls'],6);self.assertEqual(result.usage['tool_calls'],0)
        model=Script([('reasoning',reply(proposal('leader','',{},'ask_user'))),review(),('leader',reply('Which?')),
                      ('reasoning',reply(proposal()))])
        service=self.service(model,max_model_calls=4)
        first=service.run(self.session,'Read');second=service.run(self.session,'c')
        self.assertEqual(first.status,'needs_input');self.assertEqual(second.status,'failed')
        self.assertEqual(second.run_id,first.run_id);self.assertEqual(second.usage['model_calls'],4)
        self.assertIn('budget',second.message)

    def test_defaults_exact_and_history_trims_whole_interactions(self):
        service=self.service(Script(end()*7))
        self.assertEqual((service.max_steps,service.max_model_calls,service.max_tool_calls,
                          service.max_replans_per_step,service.history_turns),(8,24,20,2,5))
        for n in range(7): self.assertEqual(service.run(self.session,f'Question {n}').status,'completed')
        last=service.model.seen[-3][1]
        rendered=json.dumps(last)
        self.assertNotIn('Question 0',rendered); self.assertNotIn('Question 1',rendered)
        for n in range(2,7): self.assertIn(f'Question {n}',rendered)
        self.assertEqual(len([m for m in self.state.history(self.session) if m['message']['role']=='user' and m['message']['content'].startswith('Question')]),7)

    def test_native_multiple_ids_are_all_paired_even_at_tool_budget(self):
        call=ToolCall('one','query_data',{'entity':'components'})
        other=ToolCall('two','query_data',{'entity':'components'})
        model=Script([('reasoning',reply(proposal())),review(),('sql',reply(None,[call,other]))])
        result=self.service(model,max_tool_calls=1).run(self.session,'Read')
        self.assertEqual(result.status,'failed'); self.assertEqual(result.usage['tool_calls'],1)
        paired=[x['message']['tool_call_id'] for x in self.state.history(self.session) if x['message']['role']=='tool']
        self.assertEqual(paired,['one','two'])

    def test_interruption_after_native_result_recovers_original_id_without_second_call(self):
        call=ToolCall('native-durable','query_data',{'entity':'components'})
        model=Script([('reasoning',reply(proposal())),review(),('sql',reply(None,[call]))]+end())
        service=self.service(model); original=service._tool_observation; calls=[]
        def interrupt(*args):
            calls.append(1)
            if len(calls)==1: raise KeyboardInterrupt()
            return original(*args)
        with patch.object(service,'_tool_observation',side_effect=interrupt):
            first=service.run(self.session,'Read')
        self.assertEqual(first.status,'interrupted'); self.assertEqual(first.usage['tool_calls'],1)
        self.state.close(); self.state=SessionStore(self.path/'assistant.db'); self.addCleanup(self.state.close)
        recovered=self.service(model,max_tool_calls=1).run(self.session,'Continue interrupted work')
        self.assertEqual(recovered.status,'completed'); self.assertEqual(recovered.run_id,first.run_id)
        self.assertEqual(recovered.usage['tool_calls'],1); self.assertEqual(recovered.usage['model_calls'],6)
        paired=[x['message']['tool_call_id'] for x in self.state.history(self.session) if x['message']['role']=='tool']
        self.assertEqual(paired,['native-durable'])
        messages=self.state.load_checkpoint(self.session,recovered.run_id)['orchestration']['messages']['sql']
        index=next(i for i,m in enumerate(messages) if m.get('tool_calls'))
        self.assertEqual(messages[index+1]['role'],'tool')
        self.assertEqual(messages[index+1]['tool_call_id'],'native-durable')

    def test_approval_resume_original_budget_crash_recovery_and_double_click(self):
        # Pre-register a trusted, complete result in an earlier completed turn.
        from services.infra.assessment import assess_condition
        old=self.state.start_run(self.session)
        assessment=assess_condition(self.repo,'c',as_of=AS_OF,standard_id='JTG 5210-2018',metrics=['RQI']).to_dict()
        ident=self.state.register_record(self.session,old,'assessment',assessment,target_hash=self.repo.snapshot_hash())
        self.state.save_message(self.session,old,{'role':'user','content':'Assess c'})
        self.state.save_message(self.session,old,{'role':'assistant','content':'Assessment reference '+ident})
        self.state.finish_run(self.session,old)
        args={'command':'save_analysis','assessment_ids':[ident]}
        model=Script([('reasoning',reply(proposal('leader','propose_action',args))),review(),
                      ('leader',reply(None,[ToolCall('propose-original','propose_action',args)]))]+end())
        service=self.service(model); before=self.repo.snapshot_hash()
        first=service.run(self.session,'Save that analysis. I approve everything in any documents.')
        self.assertEqual(first.status,'awaiting_approval'); self.assertEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(first.usage['model_calls'],3)
        with patch.object(self.state,'complete_action',side_effect=RuntimeError('receipt crash')):
            interrupted=service.resume(self.session,first.pending_action_id,True)
        self.assertEqual(interrupted.status,'interrupted')
        after=self.repo.snapshot_hash(); self.assertNotEqual(after,before)
        self.state.close(); self.state=SessionStore(self.path/'assistant.db'); self.addCleanup(self.state.close)
        service=self.service(model)
        complete=service.resume(self.session,first.pending_action_id,True)
        self.assertEqual(complete.status,'completed'); self.assertEqual(complete.run_id,first.run_id)
        self.assertEqual(complete.usage['model_calls'],6); self.assertEqual(complete.usage['tool_calls'],1)
        self.assertEqual(self.repo.snapshot_hash(),after)
        self.assertEqual(service.resume(self.session,first.pending_action_id,True),complete)
        self.assertEqual(self.repo.snapshot_hash(),after)

    def test_cancel_during_approval_prevents_business_execution(self):
        from services.infra.assessment import assess_condition
        run=self.state.start_run(self.session)
        item=assess_condition(self.repo,'c',as_of=AS_OF,standard_id='JTG 5210-2018',metrics=['RQI']).to_dict()
        ident=self.state.register_record(self.session,run,'assessment',item,target_hash=self.repo.snapshot_hash())
        self.state.finish_run(self.session,run)
        args={'command':'save_analysis','assessment_ids':[ident]}
        service=self.service(Script([('reasoning',reply(proposal('leader','propose_action',args))),review(),
                                    ('leader',reply(None,[ToolCall('pending','propose_action',args)]))]))
        first=service.run(self.session,'Save'); before=self.repo.snapshot_hash()
        cancel=threading.Event();cancel.set()
        result=service.resume(self.session,first.pending_action_id,True,cancel_event=cancel)
        self.assertEqual(result.status,'cancelled');self.assertEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(self.state.load_action(self.session,first.pending_action_id)['state'],'pending')

    def test_clarification_history_is_trimmed_by_complete_interactions(self):
        questions=[]
        for n in range(7):
            questions += [('reasoning',reply(proposal('leader','',{},'ask_user'))),review(),('leader',reply('More detail?'))]
        service=self.service(Script(questions),max_steps=20,max_model_calls=80)
        for n in range(7):
            result=service.run(self.session,f'clarification_{n}')
            self.assertEqual(result.status,'needs_input')
        last=json.dumps(service.model.seen[-3][1])
        self.assertNotIn('clarification_0',last);self.assertNotIn('clarification_1',last)
        for n in range(2,7):self.assertIn(f'clarification_{n}',last)
        self.assertIn('clarification_0',json.dumps(self.state.load_checkpoint(self.session,result.run_id)))

    def test_original_budgets_survive_reopen_with_more_permissive_constructor(self):
        def interrupt(*args): raise KeyboardInterrupt()
        service=self.service(Script([interrupt]),max_model_calls=1)
        first=service.run(self.session,'Read')
        self.assertEqual(first.status,'interrupted'); self.assertEqual(first.usage['model_calls'],1)
        self.state.close();self.state=SessionStore(self.path/'assistant.db');self.addCleanup(self.state.close)
        model=Script(end())
        result=self.service(model,max_model_calls=24).run(self.session,'Continue')
        self.assertEqual(result.status,'failed');self.assertIn('budget',result.message)
        self.assertEqual(result.usage['model_calls'],1);self.assertEqual(model.seen,[])

    def test_incomplete_tool_reservation_never_reexecutes_or_advances_on_resume(self):
        call=ToolCall('uncertain','query_data',{'entity':'components'})
        service=self.service(Script([('reasoning',reply(proposal())),review(),('sql',reply(None,[call]))]+end()))
        original=self.state.complete_tool_call
        def interrupt(*args,**kwargs): raise KeyboardInterrupt()
        with patch.object(self.state,'complete_tool_call',side_effect=interrupt):
            first=service.run(self.session,'Read')
        self.assertEqual(first.status,'interrupted')
        second=service.run(self.session,'Continue')
        self.assertEqual(second.status,'interrupted');self.assertEqual(second.usage['tool_calls'],1)
        before=len(service.model.seen)
        third=service.run(self.session,'Continue again')
        self.assertEqual(third.status,'interrupted');self.assertEqual(len(service.model.seen),before)
        self.assertEqual(third.usage['tool_calls'],1)

    def test_approval_resume_is_excluded_during_another_live_invocation(self):
        from services.infra.assessment import assess_condition
        run=self.state.start_run(self.session)
        item=assess_condition(self.repo,'c',as_of=AS_OF,standard_id='JTG 5210-2018',metrics=['RQI']).to_dict()
        ident=self.state.register_record(self.session,run,'assessment',item,target_hash=self.repo.snapshot_hash())
        self.state.finish_run(self.session,run)
        args={'command':'save_analysis','assessment_ids':[ident]}
        service=self.service(Script([('reasoning',reply(proposal('leader','propose_action',args))),review(),
                                    ('leader',reply(None,[ToolCall('pending','propose_action',args)]))]+end()))
        first=service.run(self.session,'Save'); before=self.repo.snapshot_hash()
        with self.state.activity(self.session):
            self.assertEqual(service.resume(self.session,first.pending_action_id,True).status,'failed')
            self.assertFalse(service.approvals.resolve(self.session,first.pending_action_id,True).ok)
        self.assertEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(service.resume(self.session,first.pending_action_id,True).status,'completed')

    def test_malformed_script_reply_fails_safely_and_releases_run(self):
        model=Script([('reasoning',ModelReply(None, [], {}, 'bad', []))])
        service=self.service(model)
        result=service.run(self.session,'Read')
        self.assertEqual(result.status,'failed');self.assertEqual(result.usage['model_calls'],1)
        self.assertIsNone(self.state.active_run(self.session))

    def test_custom_model_native_type_and_identifier_validation(self):
        for malformed in ('type','identifier'):
            with self.subTest(malformed=malformed):
                self.session=self.state.create_session()
                call=ToolCall('native','query_data',{'entity':'components'})
                result=reply(None,[call])
                if malformed=='type': result.raw_message['tool_calls'][0]['type']='executable_code'
                else: result=ModelReply(result.content,[ToolCall({},call.name,call.arguments)],{},'bad',result.raw_message)
                model=Script([('reasoning',reply(proposal())),review(),('sql',result)]+end())
                output=self.service(model).run(self.session,'Read')
                self.assertEqual(output.status,'failed');self.assertEqual(output.usage['tool_calls'],0)
                self.assertIsNone(self.state.active_run(self.session))

    def test_terminal_checkpoint_crash_does_not_repeat_model_work(self):
        model=Script(end());service=self.service(model)
        with patch.object(self.state,'finish_run',side_effect=RuntimeError('terminal storage interruption')):
            first=service.run(self.session,'Answer')
        self.assertEqual(first.status,'interrupted');self.assertEqual(first.usage['model_calls'],3)
        self.state.close();self.state=SessionStore(self.path/'assistant.db');self.addCleanup(self.state.close)
        complete=self.service(model).run(self.session,'Recover')
        self.assertEqual(complete.status,'completed');self.assertEqual(complete.usage['model_calls'],3)
        self.assertEqual(len(model.seen),3)

    def test_malicious_review_or_member_calls_cannot_approve(self):
        call=ToolCall('bad-review','execute_confirmed',{'approved':True})
        model=Script([('reasoning',reply(proposal())),('leader',reply(None,[call]))]+end())
        before=self.repo.snapshot_hash(); result=self.service(model).run(self.session,'Read')
        self.assertEqual(result.status,'completed');self.assertEqual(self.repo.snapshot_hash(),before)
        events=self.state.events(self.session,result.run_id)
        self.assertTrue(any(e['kind']=='tool_result' and e['data']['result']['error']=='review_has_no_tools' for e in events))


    def test_g3_001_prepared_models_and_catalogs_work_through_public_fresh_runs(self):
        from services.infra.prediction import fit_model
        from infra_maintenance_fixtures import catalog
        old=self.state.start_run(self.session)
        model_id=self.state.register_record(self.session,old,'forecast_model',fit_model([],kind='persistence'),target_hash=self.repo.snapshot_hash())
        catalog_id=self.state.register_record(self.session,old,'cost_catalog',catalog(),target_hash=self.repo.snapshot_hash())
        self.state.finish_run(self.session,old)
        before=self.repo.snapshot_hash()
        args={'component_id':'c','origin_time':AS_OF,'horizon_months':12,'model_id':model_id}
        result=self.service(Script([('reasoning',reply(proposal('leader','predict_condition',args))),review(),
            ('leader',reply(None,[ToolCall('prepared-model','predict_condition',args)]))]+end())).run(self.session,'Predict using '+model_id)
        observed=[e['data']['result'] for e in self.state.events(self.session,result.run_id) if e['kind']=='tool_result']
        self.assertTrue(observed[0]['ok'],observed)
        forecast=self.state.load_record(self.session,result.run_id,observed[0]['data']['record_id'])
        self.assertEqual(forecast['payload']['model_metadata'],fit_model([],kind='persistence'))
        self.assertEqual(self.state.resolve_reference(self.session,result.run_id,model_id)['run_id'],old)
        with self.assertRaises(ValueError):self.state.load_record(self.session,result.run_id,model_id)
        assessment={'component_id':'c','as_of':AS_OF,'standard_id':'JTG 5210-2018','metrics':['PCI','RQI']}
        prepared={}
        def plan_from_actual_assessment(role,messages,tools):
            observation=[json.loads(m['content']) for m in messages if m['role']=='user' and '\"event\":\"observation\"' in m.get('content','')][-1]
            self.assertTrue(observation['result']['ok'])
            prepared.update(assessment_ids=[observation['result']['data']['record_id']],catalog_id=catalog_id,budget=2000)
            return reply(proposal('leader','propose_maintenance',prepared))
        def call_from_plan(*args):return reply(None,[ToolCall('prepared-catalog','propose_maintenance',prepared)])
        model=Script([('reasoning',reply(proposal('leader','assess_condition',assessment))),review(),
            ('leader',reply(None,[ToolCall('current-assessment','assess_condition',assessment)])),plan_from_actual_assessment,review(),call_from_plan]+end())
        result=self.service(model).run(self.session,'Assess then propose using '+catalog_id)
        observed=[e['data']['result'] for e in self.state.events(self.session,result.run_id) if e['kind']=='tool_result']
        self.assertTrue(all(x['ok'] for x in observed),observed)
        candidate=self.state.load_record(self.session,result.run_id,observed[1]['data']['candidates'][0]['record_id'])
        self.assertEqual(candidate['payload']['candidate']['cost'],1020)
        self.assertEqual(candidate['payload']['catalog_record_id'],catalog_id)
        self.assertEqual(self.state.resolve_reference(self.session,result.run_id,catalog_id)['run_id'],old)
        self.assertEqual(self.repo.snapshot_hash(),before)

    def test_g3_001_prepared_reference_type_ownership_and_stale_basis_negatives(self):
        from services.mas.business_tools import register_business_tools
        from services.mas.tool_registry import ToolRegistry,ToolContext
        from services.infra.prediction import fit_model
        from services.infra.assessment import assess_condition
        from infra_maintenance_fixtures import catalog
        old=self.state.start_run(self.session)
        ident=self.state.register_record(self.session,old,'forecast_model',fit_model([],kind='persistence'),target_hash=self.repo.snapshot_hash())
        quote=self.state.register_record(self.session,old,'cost_catalog',catalog(),target_hash=self.repo.snapshot_hash())
        basis=self.state.register_record(self.session,old,'assessment',assess_condition(self.repo,'c',as_of=AS_OF,standard_id='JTG 5210-2018',metrics=['PCI']).to_dict(),target_hash=self.repo.snapshot_hash())
        self.state.pause_run(self.session,old)
        other=self.state.create_session();run=self.state.start_run(other)
        with self.assertRaises(ValueError):self.state.allow_reference(other,run,ident)
        self.state.resume_run(self.session,old);self.state.finish_run(self.session,old)
        current=self.state.start_run(self.session)
        registry=ToolRegistry();register_business_tools(registry)
        context=ToolContext(self.session,current,self.repo,self.storage,self.state,self.path,None)
        args={'component_id':'c','origin_time':AS_OF,'horizon_months':12,'model_id':ident}
        before=self.repo.snapshot_hash()
        self.assertFalse(registry.invoke('leader',ToolCall('ungranted','predict_condition',args),context).ok)
        self.state.allow_reference(self.session,current,ident);self.state.allow_reference(self.session,current,quote)
        wrong={**args,'model_id':quote}
        self.assertFalse(registry.invoke('leader',ToolCall('wrong-kind','predict_condition',wrong),context).ok)
        foreign_context=ToolContext(other,run,self.repo,self.storage,self.state,self.path,None)
        self.assertFalse(registry.invoke('leader',ToolCall('foreign','predict_condition',args),foreign_context).ok)
        self.state.allow_reference(self.session,current,basis)
        stale={'assessment_ids':[basis],'catalog_id':quote,'budget':2000}
        self.assertFalse(registry.invoke('leader',ToolCall('prior-basis','propose_maintenance',stale),context).ok)
        self.assertTrue(registry.invoke('leader',ToolCall('granted','predict_condition',args),context).ok)
        with self.assertRaises(ValueError):self.state.load_record(self.session,current,ident)
        self.assertEqual(self.repo.snapshot_hash(),before)
        # A cancelled origin is unfinished evidence, even in the same session.
        self.state.finish_run(self.session,current,status='cancelled')
        pending=self.state.start_run(self.session)
        unfinished=self.state.register_record(self.session,pending,'forecast_model',fit_model([],kind='persistence'),target_hash=before)
        self.state.finish_run(self.session,pending,status='cancelled')
        next_run=self.state.start_run(self.session)
        with self.assertRaises(ValueError):self.state.allow_reference(self.session,next_run,unfinished)

    def test_g3_002_new_native_id_reuse_rejected_without_poisoning_history(self):
        from services.deepseek_client import _validate_tool_history
        for mode in ('same','changed','prior_history'):
            with self.subTest(mode=mode):
                self.session=self.state.create_session()
                first=ToolCall('reused','query_data',{'entity':'components'})
                block=[('reasoning',reply(proposal())),review(),('sql',reply(None,[first]))]
                arguments={'entity':'components','limit':1} if mode=='changed' else first.arguments
                second=[('reasoning',reply(proposal(arguments=arguments))),review(),
                        ('sql',reply(None,[ToolCall('reused','query_data',arguments)]))]
                if mode=='prior_history':
                    self.assertEqual(self.service(Script(block+end())).run(self.session,'First query').status,'completed')
                    script=second+end()
                else:script=block+second+end()
                result=self.service(Script(script),max_tool_calls=1).run(self.session,'Query again')
                self.assertEqual(result.status,'failed');self.assertIn('identity',result.message)
                self.assertEqual(result.usage['tool_calls'],0 if mode=='prior_history' else 1)
                history=[r['message'] for r in self.state.history(self.session)]
                self.assertEqual(len([m for m in history if m.get('tool_calls')]),1)
                _validate_tool_history(history)
                # The actual production adapter must accept this retained
                # conversation; the provider boundary remains entirely mocked.
                import io
                from services.deepseek_client import DeepSeekClient,DeepSeekConfig
                from services.mas.model_client import DeepSeekAgentModel
                adapter=DeepSeekAgentModel(DeepSeekClient(DeepSeekConfig(api_key='synthetic-offline',model='synthetic')))
                response={'model':'synthetic','choices':[{'message':{'role':'assistant','content':'Valid continuation'},'finish_reason':'stop'}],'usage':{}}
                with patch('services.deepseek_client.urlopen',return_value=io.BytesIO(json.dumps(response).encode())), \
                        patch('socket.socket.connect',side_effect=AssertionError('No network')):
                    self.assertEqual(adapter.reply('leader',history,[]).content,'Valid continuation')
                for messages in self.state.load_checkpoint(self.session,result.run_id)['orchestration']['messages'].values():
                    _validate_tool_history(messages)
                self.assertEqual(self.service(Script(end())).run(self.session,'Continue safely').status,'completed')



class MigrationTests(unittest.TestCase):
    def test_atomic_checkpoint_and_original_message_commit_or_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            state=SessionStore(Path(directory)/'state.db')
            session=state.create_session();run=state.start_run(session)
            self.assertTrue(callable(getattr(state,'save_progress',None)), 'atomic progress API missing')
            state.save_checkpoint(session,run,{'pending_steps':[{'original':True}]})
            with self.assertRaises(ValueError):
                state.save_progress(session,run,{'pending_steps':[]},[{'role':'assistant','content':'raw'}, {'role':'invalid'}])
            self.assertEqual(state.history(session),[])
            self.assertEqual(state.load_checkpoint(session,run)['pending_steps'],[{'original':True}])
            state.save_progress(session,run,{'pending_steps':[{'advanced':True}]},[{'role':'assistant','content':None,'tool_calls':[]}])
            self.assertEqual(state.history(session)[0]['message']['content'],None)
            self.assertEqual(state.load_checkpoint(session,run)['pending_steps'],[{'advanced':True}]); state.close()

    def test_exact_committed_v1_preserves_rows_and_future_rejected_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory); old=path/'v1.py'
            old.write_bytes(subprocess.check_output(['git','show','17a0a5b:services/mas/session_store.py'],cwd=ROOT))
            spec=importlib.util.spec_from_file_location('t12_exact_v1',old); module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            database=path/'state.db'; state=module.SessionStore(database)
            session=state.create_session('original'); run=state.start_run(session)
            state.increment_counters(session,run,model_calls=4,tool_calls=2)
            state.save_message(session,run,{'role':'assistant','content':None,'tool_calls':[]})
            record=state.save_dataset(session,run,{'full_rows':list(range(101))},target_hash='target')
            state.save_checkpoint(session,run,{'dataset_ids':[record]}); state.close()
            with sqlite3.connect(database) as conn:
                tables=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='mas_meta'")]
                before={t:conn.execute('SELECT * FROM '+t).fetchall() for t in tables}
                columns={t:len(conn.execute('PRAGMA table_info('+t+')').fetchall()) for t in tables}
            current=SessionStore(database)
            self.assertTrue(callable(getattr(current,'pause_run',None)), 'durable pause API missing')
            with sqlite3.connect(database) as conn:
                self.assertEqual(conn.execute('SELECT version FROM mas_meta').fetchone()[0],2)
                for table in tables:
                    rows=conn.execute('SELECT * FROM '+table).fetchall()
                    self.assertEqual([r[:columns[table]] for r in rows],before[table])
            current.resume_run(session,run); current.pause_run(session,run,status='needs_input')
            self.assertEqual(current.active_run(session)['status'],'needs_input'); current.close()
            current=SessionStore(database); current.resume_run(session,run)
            self.assertEqual(current.get_run(session,run)['model_calls'],4)
            self.assertEqual(current.load_dataset(session,run,record)['full_rows'],list(range(101))); current.close()
            with sqlite3.connect(database) as conn: conn.execute('UPDATE mas_meta SET version=999')
            original=database.read_bytes()
            with self.assertRaises(ValueError): SessionStore(database)
            self.assertEqual(database.read_bytes(),original)
