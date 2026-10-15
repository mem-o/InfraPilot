"""T12 trusted confirmation boundaries; disposable synthetic business/state only."""
import importlib
import importlib.util
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import test_decision_execution as fixtures
from services.mas.session_store import SessionStore
from services.mas.contracts import ToolCall
from services.mas.tool_registry import ToolContext, ToolRegistry

COMMANDS = ('dispatch_legacy_plan', 'save_analysis', 'approve_maintenance', 'import_batch')


def api(test):
    test.assertIsNotNone(importlib.util.find_spec('services.mas.approval'), 'T12 approval boundary missing')
    return importlib.import_module('services.mas.approval')


class ApprovalTests(unittest.TestCase):
    candidate = fixtures.ExecutionTests.candidate
    payload = fixtures.ExecutionTests.payload
    rows = fixtures.ExecutionTests.rows

    def setUp(self):
        fixtures.ExecutionTests.setUp(self)
        self.state = SessionStore(self.path / 'assistant.db')
        self.addCleanup(self.state.close)
        self.session = self.state.create_session()
        self.run = self.state.start_run(self.session)

    def service(self, state=None):
        return api(self).ApprovalService(state or self.state, self.repo, self.storage, self.path / 'orders')

    def references(self, command):
        payload = self.payload(command)
        target = self.repo.snapshot_hash()
        def register(kind, value):
            return self.state.register_record(self.session, self.run, kind, value, target_hash=target)
        if command == 'save_analysis':
            return {'assessment_ids': [register('assessment', x) for x in payload['assessments']],
                    'forecast_ids': [register('forecast', x) for x in payload['forecasts']]}
        kind = {'dispatch_legacy_plan':'legacy_plan', 'approve_maintenance':'maintenance_candidate',
                'import_batch':'import_preview'}[command]
        return {'record_id': register(kind, payload['batch'] if command == 'import_batch' else payload)}

    def propose(self, command):
        return self.service().propose(self.session, self.run, command, self.references(command), self.repo.snapshot_hash())

    def test_all_four_confirmation_denial_no_business_writes(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                before = self.repo.snapshot_hash()
                with sqlite3.connect(self.repo.db_path) as conn: full_before=list(conn.iterdump())
                action = self.propose(command)
                self.assertEqual(self.repo.snapshot_hash(), before)
                result = self.service().resolve(self.session, action.id, False)
                self.assertEqual(result.error, 'approval_denied')
                self.assertEqual(self.repo.snapshot_hash(), before)
                self.assertEqual(self.service().resolve(self.session, action.id, True).error, 'approval_denied')
                with sqlite3.connect(self.repo.db_path) as conn: self.assertEqual(list(conn.iterdump()), full_before)
        self.assertFalse((self.path/'orders').exists())

    def test_all_four_only_target_changed_and_double_click_once(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                action = self.propose(command)
                before = {t:self.rows(t) for t in ('inspections','decisions','infra_assets','infra_observations',
                          'infra_assessments','infra_forecasts','infra_maintenance')}
                result = self.service().resolve(self.session, action.id, True)
                self.assertTrue(result.ok, result)
                self.assertEqual(result.data['state'], 'committed')
                after = self.repo.snapshot_hash()
                self.assertEqual(self.service().resolve(self.session, action.id, True), result)
                self.assertEqual(self.repo.snapshot_hash(), after)
                self.assertEqual(self.rows('infra_observations'), before['infra_observations'])
                if command != 'dispatch_legacy_plan':
                    self.assertEqual(self.rows('inspections'), before['inspections'])
                    self.assertEqual(self.rows('decisions'), before['decisions'])
                if command != 'import_batch': self.assertEqual(self.rows('infra_assets'), before['infra_assets'])
                if command not in ('save_analysis', 'approve_maintenance'):
                    self.assertEqual(self.rows('infra_assessments'), before['infra_assessments'])
                    self.assertEqual(self.rows('infra_forecasts'), before['infra_forecasts'])
                if command != 'approve_maintenance': self.assertEqual(self.rows('infra_maintenance'), before['infra_maintenance'])
        self.assertEqual(len(self.storage.list_decisions()), 1)

    def test_all_four_cross_session_wrong_hash_and_forged_payload_rejected(self):
        other = self.state.create_session()
        for command in COMMANDS:
            with self.subTest(command=command):
                refs = self.references(command)
                before = self.repo.snapshot_hash()
                with self.assertRaises(ValueError): self.service().propose(self.session, self.run, command, refs, '0'*64)
                with self.assertRaises(ValueError): self.service().propose(self.session, self.run, command, self.payload(command), before)
                action = self.service().propose(self.session, self.run, command, refs, before)
                self.assertEqual(self.service().resolve(other, action.id, True).error, 'unknown_action')
                self.assertEqual(self.repo.snapshot_hash(), before)

    def test_all_four_stale_first_confirmation_needs_new_preview_and_consent(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                action = self.propose(command)
                self.storage.set_setting('monthly_budget', str(500 + len(command)))
                before = self.repo.snapshot_hash()
                result = self.service().resolve(self.session, action.id, True)
                self.assertEqual(result.error, 'stale_preview')
                self.assertEqual(self.repo.snapshot_hash(), before)
                self.assertEqual(self.service().resolve(self.session, action.id, True).error, 'stale_preview')
                replacement = self.propose(command)
                self.assertNotEqual(replacement.id, action.id)
                self.assertEqual(self.repo.snapshot_hash(), before)
                self.assertTrue(self.service().resolve(self.session, replacement.id, True).ok)

    def test_all_four_crash_after_commit_replays_original_receipt_after_hash_advanced(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                action = self.propose(command)
                original = self.state.complete_action
                def crash(*args, **kwargs):
                    raise RuntimeError('synthetic session receipt interruption')
                with patch.object(self.state, 'complete_action', side_effect=crash):
                    with self.assertRaises(RuntimeError): self.service().resolve(self.session, action.id, True)
                descriptor = self.state.load_action(self.session, action.id)
                self.assertEqual(descriptor['state'], 'approved')
                self.assertTrue(descriptor['approved'])
                self.assertEqual(descriptor['expected_hash'], action.expected_hash)
                self.assertEqual(descriptor['operation_id'], action.operation_id)
                after = self.repo.snapshot_hash()
                self.state.close()
                self.state = SessionStore(self.path/'assistant.db')
                self.addCleanup(self.state.close)
                result = self.service().resolve(self.session, action.id, True)
                self.assertTrue(result.ok, result)
                self.assertEqual(self.repo.snapshot_hash(), after)
                self.assertEqual(self.service().resolve(self.session, action.id, True), result)
                self.assertEqual(self.state.get_run(self.session,self.run)['status'],'interrupted')
                self.state.resume_run(self.session,self.run)  # Explicitly prepare the next independent command.

    def test_all_four_durable_approval_precedes_boundary_and_precommit_retry(self):
        module=api(self); actual=module.execute_confirmed
        for command in COMMANDS:
            with self.subTest(command=command):
                action=self.propose(command); before=self.repo.snapshot_hash()
                def interrupted(*args,**kwargs):
                    descriptor=self.state.load_action(self.session,action.id)
                    self.assertEqual(descriptor['state'],'approved');self.assertIs(descriptor['approved'],True)
                    self.assertEqual(kwargs['operation_id'],action.operation_id)
                    self.assertEqual(kwargs['expected_hash'],action.expected_hash)
                    self.assertEqual(args[1],action.payload)
                    raise RuntimeError('before business commit')
                with patch.object(module,'execute_confirmed',side_effect=interrupted):
                    self.assertEqual(self.service().resolve(self.session,action.id,True).error,'execution_interrupted')
                self.assertEqual(self.repo.snapshot_hash(),before)
                self.state.close();self.state=SessionStore(self.path/'assistant.db');self.addCleanup(self.state.close)
                result=self.service().resolve(self.session,action.id,True)
                self.assertTrue(result.ok,result)
                self.assertEqual(self.state.load_action(self.session,action.id)['operation_id'],action.operation_id)
                self.assertEqual(self.state.get_run(self.session,self.run)['status'],'interrupted')
                self.state.resume_run(self.session,self.run)  # Explicitly prepare the next independent command.

    def test_all_four_precommit_retry_after_change_requires_new_preview(self):
        module=api(self)
        for command in COMMANDS:
            with self.subTest(command=command):
                action=self.propose(command)
                with patch.object(module,'execute_confirmed',side_effect=RuntimeError('before business commit')):
                    self.assertEqual(self.service().resolve(self.session,action.id,True).error,'execution_interrupted')
                self.storage.set_setting('changed_input',command)
                before=self.repo.snapshot_hash()
                self.assertEqual(self.service().resolve(self.session,action.id,True).error,'stale_preview')
                self.assertEqual(self.repo.snapshot_hash(),before)
                replacement=self.propose(command)
                self.assertNotEqual(replacement.operation_id,action.operation_id)
                self.assertEqual(self.repo.snapshot_hash(),before)
                self.assertTrue(self.service().resolve(self.session,replacement.id,True).ok)

    def test_only_leader_proposal_tool_no_approval_or_payload_escape(self):
        registry = ToolRegistry()
        self.service().register_tool(registry)
        self.assertEqual([x['function']['name'] for x in registry.schemas('leader')], ['propose_action'])
        self.assertEqual(registry.schemas('reasoning'), [])
        self.assertEqual(registry.schemas('sql'), [])
        context = ToolContext(self.session, self.run, self.repo, self.storage, self.state, self.path, None)
        before = self.repo.snapshot_hash()
        for n, arguments in enumerate(({'command':'save_analysis','payload':self.payload('save_analysis'), 'approved':True},
                                       {'command':'execute_confirmed','record_ids':[]})):
            result = registry.invoke('leader', ToolCall(str(n), 'propose_action', arguments), context)
            self.assertFalse(result.ok)
        for n, name in enumerate(('resolve','resume','execute_confirmed')):
            self.assertFalse(registry.invoke('leader', ToolCall('fake'+str(n), name, {'approved':True}), context).ok)
        self.assertEqual(self.repo.snapshot_hash(), before)

    def test_changed_output_destination_requires_new_preview(self):
        destination=self.path/'orders';destination.mkdir()
        service=self.service()
        action=service.propose(self.session,self.run,'dispatch_legacy_plan',self.references('dispatch_legacy_plan'),self.repo.snapshot_hash())
        destination.rmdir();elsewhere=self.path/'elsewhere';elsewhere.mkdir()
        destination.symlink_to(elsewhere,target_is_directory=True)
        before=self.repo.snapshot_hash()
        result=service.resolve(self.session,action.id,True)
        self.assertEqual(result.error,'action_binding_mismatch')
        self.assertEqual(self.repo.snapshot_hash(),before);self.assertEqual(list(elsewhere.iterdir()),[])

    def test_dispatch_returns_committed_artifact_manifest(self):
        action=self.propose('dispatch_legacy_plan')
        result=self.service().resolve(self.session,action.id,True)
        self.assertTrue(result.ok)
        self.assertEqual(result.artifacts,result.data['manifest'])
        self.assertEqual(len(result.artifacts),2)
        for item in result.artifacts:
            self.assertTrue(Path(item['path']).is_file())
            self.assertEqual(Path(item['path']).parent,self.path/'orders')

    def test_full_legacy_snapshot_not_capped_at_model_preview(self):
        from datetime import datetime
        self.storage.set_setting('monthly_budget','1000000')
        for n in range(105):
            self.storage.save_inspection({'id':f'full-{n}','severity_level':'高','severity_score':88,
                'dominant_label':'crack','created_at':datetime.now().strftime('%Y-%m-%d %H:%M:%S'),'status':'new'})
        action=self.propose('dispatch_legacy_plan')
        self.assertEqual(len(action.payload['inspections']),107)
        self.assertEqual(len(action.payload['plan']['linked_inspection_ids']),107)
        result=self.service().resolve(self.session,action.id,True)
        self.assertTrue(result.ok,result);self.assertEqual(result.data['affected_count'],107)
        self.assertEqual(len(json.loads(self.storage.list_decisions()[0]['linked_inspection_ids'])),107)

    def pending_mas(self,command):
        from services.mas.orchestrator import MASService
        from test_mas_core import Script,reply,proposal,review,end
        refs=self.references(command);self.state.finish_run(self.session,self.run)
        args={'command':command,**refs}
        model=Script([('reasoning',reply(proposal('leader','propose_action',args))),review(),
                      ('leader',reply(None,[ToolCall('pending-'+command,'propose_action',args)]))]+end())
        service=MASService(model,self.state,self.repo,self.storage,self.path/'orders')
        result=service.run(self.session,'Prepare '+command)
        self.assertEqual(result.status,'awaiting_approval');self.run=result.run_id
        return service,result

    def test_g3_003_direct_resolve_preserves_public_mas_continuation(self):
        for command in COMMANDS:
            for mode in ('approve','deny','stale','precommit','postcommit'):
                with self.subTest(command=command,mode=mode):
                    case=ApprovalTests('runTest');case.setUp()
                    try:
                        service,first=case.pending_mas(command)
                        if mode=='stale':case.storage.set_setting('changed','stale')
                        before=case.repo.snapshot_hash()
                        if mode=='postcommit':
                            with patch.object(case.state,'complete_action',side_effect=RuntimeError('receipt interruption')):
                                with case.assertRaises(RuntimeError):service.approvals.resolve(case.session,first.pending_action_id,True)
                        elif mode=='precommit':
                            with patch('services.mas.approval.execute_confirmed',side_effect=RuntimeError('before commit')):
                                case.assertEqual(service.approvals.resolve(case.session,first.pending_action_id,True).error,'execution_interrupted')
                        else:service.approvals.resolve(case.session,first.pending_action_id,mode!='deny')
                        case.assertNotEqual(case.state.get_run(case.session,first.run_id)['status'],'running')
                        case.assertNotEqual(service.run(case.session,'Continue').status,'failed')
                        after=case.repo.snapshot_hash()
                        result=service.resume(case.session,first.pending_action_id,mode!='deny')
                        case.assertEqual(result.status,'completed');case.assertEqual(result.run_id,first.run_id)
                        case.assertEqual(result.usage['model_calls'],6);case.assertEqual(result.usage['tool_calls'],1)
                        if mode!='precommit':case.assertEqual(case.repo.snapshot_hash(),after)
                        if mode in ('deny','stale'):case.assertEqual(case.repo.snapshot_hash(),before)
                    finally:case.doCleanups()


    def test_g3_004_all_commands_preserve_uncertain_actions_after_false_cancel_or_binding_error(self):
        import threading
        for command in COMMANDS:
            for stage in ('precommit','postcommit'):
                for decision in ('false','cancel','binding'):
                    with self.subTest(command=command,stage=stage,decision=decision):
                        case=ApprovalTests('runTest');case.setUp()
                        try:
                            service,first=case.pending_mas(command)
                            descriptor=case.state.load_action(case.session,first.pending_action_id)
                            if stage=='postcommit':
                                with patch.object(case.state,'complete_action',side_effect=RuntimeError('receipt interruption')):
                                    initial=service.resume(case.session,first.pending_action_id,True)
                            else:
                                with patch('services.mas.approval.execute_confirmed',side_effect=RuntimeError('before commit')):
                                    initial=service.resume(case.session,first.pending_action_id,True)
                            case.assertEqual(initial.status,'interrupted')
                            with sqlite3.connect(case.repo.db_path) as conn:before=list(conn.iterdump())
                            cancel=threading.Event()
                            if decision=='cancel':cancel.set()
                            if decision=='binding':service.approvals.output_dir=case.path/'changed-destination'
                            result=service.resume(case.session,first.pending_action_id,decision!='false',cancel_event=cancel)
                            case.assertEqual(result.status,'interrupted')
                            case.assertEqual(result.pending_action_id,first.pending_action_id)
                            case.assertEqual(result.usage,initial.usage)
                            current=case.state.load_action(case.session,first.pending_action_id)
                            case.assertEqual(current['state'],'approved');case.assertIsNone(current['result'])
                            for key in ('command','operation_id','payload','payload_hash','expected_hash','output_dir','business_path','references'):
                                case.assertEqual(current[key],descriptor[key])
                            with sqlite3.connect(case.repo.db_path) as conn:case.assertEqual(list(conn.iterdump()),before)
                            # An explicit later True authorizes retry of this exact original
                            # descriptor; False/cancel never executes or silently refreshes it.
                            service.approvals.output_dir=case.path/'orders'
                            final=service.resume(case.session,first.pending_action_id,True)
                            case.assertEqual(final.status,'completed');case.assertEqual(final.run_id,first.run_id)
                            case.assertEqual(final.usage['model_calls'],6);case.assertEqual(final.usage['tool_calls'],1)
                            saved=case.state.load_action(case.session,first.pending_action_id)
                            case.assertEqual(saved['state'],'committed');case.assertTrue(saved['result']['ok'])
                            if stage=='postcommit':
                                with sqlite3.connect(case.repo.db_path) as conn:case.assertEqual(list(conn.iterdump()),before)
                            self.assertEqual(service.resume(case.session,first.pending_action_id,True),final)
                        finally:case.doCleanups()

    def test_prior_completed_same_session_reference_retains_original_provenance(self):
        refs = self.references('save_analysis')
        first_run = self.run
        self.state.finish_run(self.session, self.run)
        self.run = self.state.start_run(self.session)
        with self.assertRaises(ValueError):
            self.service().propose(self.session, self.run, 'save_analysis', refs, self.repo.snapshot_hash())
        for record in refs['assessment_ids'] + refs['forecast_ids']:
            self.state.allow_reference(self.session, self.run, record)
            self.assertEqual(self.state.resolve_reference(self.session, self.run, record)['run_id'], first_run)
        action = self.service().propose(self.session, self.run, 'save_analysis', refs, self.repo.snapshot_hash())
        self.assertEqual({r['run_id'] for r in action.references}, {first_run})
        self.assertTrue(self.service().resolve(self.session, action.id, True).ok)
        foreign = self.state.create_session(); foreign_run = self.state.start_run(foreign)
        with self.assertRaises(ValueError): self.state.allow_reference(foreign, foreign_run, refs['assessment_ids'][0])
