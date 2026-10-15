"""Trusted application confirmation, deliberately absent from model permissions.

Models may propose only local owned reference IDs. The durable original payload,
operation, destination and decision precede every T5 call; retries never rebuild
those inputs and always let T5 inspect its receipt before its stale-state gate.
"""
from dataclasses import dataclass, asdict
from pathlib import Path
from uuid import uuid4

from services.decision_execution import execute_confirmed
from services.infra.contracts import content_hash
from services.mas.contracts import ToolResult
from services.mas.session_store import _encode

COMMANDS = ('dispatch_legacy_plan', 'save_analysis', 'approve_maintenance', 'import_batch')


@dataclass(frozen=True)
class PendingAction:
    id: str
    session_id: str
    run_id: str
    command: str
    payload: dict
    expected_hash: str
    payload_hash: str
    operation_id: str
    output_dir: str
    business_path: str
    references: list


class ApprovalService:
    def __init__(self, sessions, repo, storage, output_dir):
        self.sessions = sessions
        self.repo = repo
        self.storage = storage
        self.output_dir = Path(output_dir).resolve()
        if Path(repo.db_path).resolve() != Path(storage.db_path).resolve() or sessions.path == Path(repo.db_path).resolve():
            raise ValueError('Confirmation requires separate assistant state and one business target')

    def _resolve_payload(self, session_id, run_id, command, references):
        if command not in COMMANDS or not isinstance(references, dict):
            raise ValueError('Unknown command or reference shape')
        records = []
        def record(ident, kind):
            if not isinstance(ident, str):
                raise ValueError('Only registered record IDs are permitted')
            item = self.sessions.resolve_reference(session_id, run_id, ident, kind=kind)
            records.append(item)
            return item['payload']
        if command == 'save_analysis':
            if set(references) - {'assessment_ids', 'forecast_ids'} or not references:
                raise ValueError('Analysis requires reference IDs only')
            payload = {}
            for key, kind in (('assessment_ids','assessment'), ('forecast_ids','forecast')):
                ids = references.get(key, [])
                if not isinstance(ids, list) or len(set(ids)) != len(ids):
                    raise ValueError('Unique registered ID lists required')
                payload[{'assessment':'assessments','forecast':'forecasts'}[kind]] = [record(i, kind) for i in ids]
            if not records:
                raise ValueError('Analysis requires at least one basis')
        else:
            if set(references) != {'record_id'}:
                raise ValueError('Command requires one registered record ID')
            kind = {'dispatch_legacy_plan':'legacy_plan', 'approve_maintenance':'maintenance_candidate',
                    'import_batch':'import_preview'}[command]
            stored = record(references['record_id'], kind)
            if command == 'dispatch_legacy_plan':
                if stored.get('needs_migration'):
                    raise ValueError('Business migration and a new preview are required')
                payload = {k:stored[k] for k in ('plan','inspections')}
            elif command == 'approve_maintenance':
                payload = {k:stored[k] for k in ('candidate','assessments','forecasts')}
            else:
                payload = {'batch':stored, 'content_hash':stored['content_hash']}
        targets = {r['target_hash'] for r in records}
        if len(targets) != 1:
            raise ValueError('All references must share the original business target')
        return payload, records, next(iter(targets))

    def propose(self, session_id, run_id, command, payload, snapshot_hash):
        resolved, records, target = self._resolve_payload(session_id, run_id, command, payload)
        if snapshot_hash != target:
            raise ValueError('Preview target differs from registered snapshot')
        action = PendingAction('action:'+uuid4().hex, session_id, run_id, command, resolved, target,
            content_hash(resolved), 'mas:'+uuid4().hex, str(self.output_dir), str(Path(self.repo.db_path).resolve()),
            [{k:r[k] for k in ('id','session_id','run_id','kind','content_hash','target_hash','tool_call_id')} for r in records])
        self.sessions.create_action(session_id, run_id, asdict(action))
        return action

    def register_tool(self, registry):
        text = {'type':'string','minLength':1,'maxLength':256}
        schema = {'type':'object','properties':{
            'command':{'type':'string','enum':list(COMMANDS)}, 'record_id':text,
            'assessment_ids':{'type':'array','items':text,'maxItems':100},
            'forecast_ids':{'type':'array','items':text,'maxItems':100}},
            'required':['command'],'additionalProperties':False,
            'description':'Prepare an owned local snapshot for a separate human application confirmation. Never executes it.'}
        def handler(arguments, context):
            command = arguments['command']; refs = {k:v for k,v in arguments.items() if k != 'command'}
            _, _, target = self._resolve_payload(context.session_id, context.run_id, command, refs)
            action = self.propose(context.session_id, context.run_id, command, refs, target)
            return ToolResult(True, {'pending_action_id':action.id, 'command':command,
                'expected_hash':target, 'payload_hash':action.payload_hash, 'references':action.references,
                'status':'awaiting_approval'})
        registry.register('propose_action', schema, {'leader'}, handler)

    def resolve(self, session_id, action_id, approved):
        """Trusted local application event API, never a model/document instruction.

        The UI/event caller must bind its displayed action ID/session/hash. An ID
        identifies one immutable preview. This backend has no GUI integration.
        """
        if type(approved) is not bool:
            return ToolResult(False, error='invalid_decision')
        try:
            action = self.sessions.load_action(session_id, action_id)
        except ValueError:
            return ToolResult(False, error='unknown_action')
        try:
            with self.sessions.activity(session_id):
                if action['result'] is not None:
                    return ToolResult(**action['result'])
                run = self.sessions.get_run(session_id, action['run_id'])
                resumed = run['status'] in ('interrupted','needs_input','awaiting_approval')
                if resumed:
                    self.sessions.resume_run(session_id, action['run_id'])
                try:
                    return self._resolve_owned(session_id, action_id, approved)
                finally:
                    # Standalone resolution owns only this temporary acquisition.
                    # Leave the MAS checkpoint resumable even when receipt saving
                    # fails after the business commit. Never pause a live owner.
                    if resumed:
                        self.sessions.pause_run(session_id,action['run_id'],status=run['status'])
        except ValueError:
            return ToolResult(False, error='session_busy_or_invalid_action')

    def _resolve_owned(self, session_id, action_id, approved):
        """Internal continuation while MASService already owns the session lease."""
        if type(approved) is not bool:
            return ToolResult(False, error='invalid_decision')
        action = self.sessions.load_action(session_id, action_id)
        if action['result'] is not None:
            return ToolResult(**action['result'])
        if (action['business_path'] != str(Path(self.repo.db_path).resolve()) or
                action['output_dir'] != str(self.output_dir.resolve()) or content_hash(action['payload']) != action['payload_hash']):
            return ToolResult(False, error='action_binding_mismatch')
        if action['state'] == 'approved' and not approved:
            return ToolResult(False, error='execution_uncertain_requires_review')
        action = self.sessions.decide_action(session_id, action_id, approved)
        if action['state'] == 'denied':
            result = ToolResult(False, error='approval_denied')
            self.sessions.complete_action(session_id, action_id, 'denied', result)
            return result
        # Do not preflight current hash: a committed receipt must win over a
        # subsequently advanced business snapshot. T5 performs both checks.
        try:
            receipt = execute_confirmed(action['command'], action['payload'], operation_id=action['operation_id'],
                expected_hash=action['expected_hash'], repo=self.repo, storage=self.storage, output_dir=Path(action['output_dir']))
        except ValueError:
            stale = self.repo.snapshot_hash() != action['expected_hash']
            state = 'stale' if stale else 'needs_review'
            result = ToolResult(False, error='stale_preview' if stale else 'execution_rejected')
        except Exception:
            # Original approved descriptor remains retryable; outcome may have
            # committed in the business DB before the exception was observed.
            return ToolResult(False, error='execution_interrupted')
        else:
            state = 'committed' if receipt.get('state') == 'committed' else 'needs_review'
            result = ToolResult(state == 'committed', receipt,
                artifacts=receipt.get('manifest',[]) if state == 'committed' else [],
                error=None if state == 'committed' else 'execution_needs_review')
        self.sessions.complete_action(session_id, action_id, state, result)
        return result
