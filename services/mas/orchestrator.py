"""Offline-testable three-role loop with durable budgets and application approval.

The model is untrusted even when injected by an application. Registry checks and
reviewed-step binding are independent of both prompts and model self-scores.
"""
from dataclasses import dataclass, field, asdict
import json
from pathlib import Path

from services.deepseek_client import DeepSeekError, _validate_calls, _validate_tool_history
from services.mas.approval import ApprovalService
from services.mas.business_tools import register_business_tools
from services.mas.contracts import ModelReply, ToolCall, ToolResult, StepProposal, StepReview, parse_tool_arguments
from services.mas.prompts import ROLES, PROMPTS, EXTENDED_ROLES, EXTENDED_PROMPTS
from services.mas.session_store import _encode
from services.mas.tool_registry import ToolRegistry, ToolContext


@dataclass(frozen=True)
class RunResult:
    run_id: str | None
    status: str
    message: str
    artifacts: list = field(default_factory=list)
    pending_action_id: str | None = None
    usage: dict = field(default_factory=dict)


class _Stop(Exception):
    def __init__(self, status, message): self.status, self.message = status, message


class MASService:
    def __init__(self, model, sessions, repo, storage, artifact_dir, *, max_steps=8, max_model_calls=24,
                 max_tool_calls=20, max_replans_per_step=2, history_turns=5, phase='core', knowledge=None):
        for value in (max_steps,max_model_calls,max_tool_calls,max_replans_per_step,history_turns):
            if type(value) is not int or value < 1:
                raise ValueError('Run limits must be positive integers')
        if phase not in ('core', 'extended'): raise ValueError('Unknown agent phase')
        self.agent_phase, self.knowledge = phase, knowledge
        self.roles = ROLES if phase == 'core' else EXTENDED_ROLES
        self.prompts = PROMPTS if phase == 'core' else EXTENDED_PROMPTS
        self.model, self.sessions, self.repo, self.storage = model, sessions, repo, storage
        self.artifact_dir = Path(artifact_dir).resolve()
        self.max_steps, self.max_model_calls, self.max_tool_calls = max_steps, max_model_calls, max_tool_calls
        self.max_replans_per_step, self.history_turns = max_replans_per_step, history_turns
        self.registry = ToolRegistry(); register_business_tools(self.registry, phase=phase)
        self.approvals = ApprovalService(sessions, repo, storage, self.artifact_dir)
        self.approvals.register_tool(self.registry)

    def _context(self, session, run, cancel):
        return ToolContext(session, run, self.repo, self.storage, self.sessions, self.artifact_dir, cancel, knowledge=self.knowledge)

    def _event(self, session, run, kind, data, callback):
        self.sessions.append_event(session, run, kind, data)
        if callback:
            try: callback({'kind':kind, 'data':json.loads(_encode(data))})
            except Exception: pass  # A display callback must not replay or authorize work.

    def _save(self, session, run, state):
        messages = state.pop('_unsaved_messages', [])
        try:
            self.sessions.save_progress(session, run, {'orchestration':state,
                'pending_steps':[state['proposal']] if state.get('proposal') else [],
                'model_messages':[{'member':role,'messages':state['messages'][role]} for role in self.roles],
                'dataset_ids':state['dataset_ids']}, messages)
        except BaseException:
            state['_unsaved_messages'] = messages
            raise

    def _history(self, session):
        groups = []
        for item in self.sessions.history(session):
            message = item['message']
            if message['role'] == 'user' or not groups: groups.append([])
            groups[-1].append(message)
        return [m for group in groups[-self.history_turns:] for m in group]

    def _compatible(self, state):
        return (state.get('agent_phase','core') == self.agent_phase
                and tuple(state.get('roles',ROLES)) == self.roles
                and set(state.get('messages',{})) == set(self.roles)
                and set(state.get('turn_starts',{})) == set(self.roles))

    def _new_state(self, session, run, user_text):
        references=[]
        for record_id in self.sessions.available_references(session):
            self.sessions.allow_reference(session, run, record_id)
            record=self.sessions.resolve_reference(session,run,record_id)
            summary={'id':record_id,'kind':record['kind'],'content_hash':record['content_hash']}
            if record['kind']=='dataset':
                data=record['payload']; summary.update(filters=data['snapshot']['filters'],
                    source_counts=data['snapshot']['source_counts'],total_count=data['snapshot']['total_count'],
                    result_count=len(data['result_rows']),fields=sorted({k for row in data['result_rows'] for k in row}))
            references.append(summary)
        self.sessions.save_message(session, run, {'role':'user','content':user_text})
        history = self._history(session)
        messages={role:[{'role':'system','content':self.prompts[role]}]+json.loads(_encode(history)) for role in self.roles}
        starts={role:[n+1 for n,m in enumerate(history) if m['role']=='user'] for role in self.roles}
        if self.agent_phase=='extended':
            # Use each member's own durable native history. The global audit log
            # deliberately mixes members and is never an extended model context.
            previous=None
            run_ids=list(dict.fromkeys(item['run_id'] for item in self.sessions.history(session)))
            for old in reversed(run_ids):
                if old==run: continue
                candidate=self.sessions.load_checkpoint(session,old).get('orchestration')
                if candidate and self._compatible(candidate):
                    previous=candidate; break
            messages={}; starts={}
            for role in self.roles:
                messages[role]=json.loads(_encode(previous['messages'][role])) if previous else [{'role':'system','content':self.prompts[role]}]
                starts[role]=list(previous['turn_starts'][role]) if previous else []
                starts[role].append(len(messages[role]))
                messages[role].append({'role':'user','content':user_text})
        state={'phase':'plan','agent_phase':self.agent_phase,'roles':list(self.roles),'steps':0,'replans':0,'proposal':None,
                'messages':messages,'pending_calls':[],'pending_index':0,'pending_action_id':None,
                'dataset_ids':[],'record_ids':[],'artifacts':[],'total_tokens':0,
                'limits':{key:getattr(self,key) for key in ('max_steps','max_model_calls','max_tool_calls','max_replans_per_step','history_turns')},
                'turn_starts':starts}
        if references:
            self._broadcast(state,{'event':'available_references','references':references})
        return state

    def _broadcast(self, state, value, *, exclude=None):
        message = {'role':'user','content':_encode(value)}
        for role in self.roles:
            if role != exclude: state['messages'][role].append(message.copy())

    def _usage(self, session, run, state):
        current = self.sessions.get_run(session, run)
        return {k:current[k] for k in ('model_calls','tool_calls')} | {'steps':state.get('steps',0),'total_tokens':state.get('total_tokens',0)}

    def _finish(self, session, run, state, status, message, callback):
        pending = state.get('pending_action_id')
        if status in ('completed','failed','cancelled') and pending:
            action = self.sessions.load_action(session,pending)
            if action['approved'] is True and action['result'] is None:
                # A cancellation stops new work, not receipt recovery ownership.
                status='interrupted'
                message='The approved operation has an unresolved outcome; its original preview remains recoverable.'
        if status in ('failed','cancelled') and state.get('phase') == 'tools':
            for pending in state['pending_calls'][state['pending_index']:]:
                self._tool_observation(session,run,state,state['tool_role'],ToolCall(**pending),
                                       ToolResult(False,error='not_executed_'+status))
            state['pending_index'] = len(state['pending_calls'])
        result = RunResult(run, status, message, state['artifacts'], state.get('pending_action_id'), self._usage(session,run,state))
        state['last_result'] = asdict(result)
        if status in ('completed','failed','cancelled'): state['terminal_status']=status
        self._save(session, run, state)
        self._event(session,run,'run_status',{'status':status,'message':message},callback)
        if status in ('needs_input','awaiting_approval','interrupted'):
            self.sessions.pause_run(session,run,status=status)
        else: self.sessions.finish_run(session,run,status=status)
        return result

    @staticmethod
    def _cancel(cancel):
        if cancel is not None and cancel.is_set(): raise _Stop('cancelled','Cancelled; completed observations are retained.')

    def _model(self, session, run, state, role, instruction, tools, cancel):
        self._cancel(cancel)
        if self.sessions.get_run(session,run)['model_calls'] >= state['limits']['max_model_calls']:
            raise _Stop('failed','Model call budget exhausted; partial observations are retained.')
        state['messages'][role].append({'role':'user','content':instruction})
        self._save(session,run,state)
        self.sessions.increment_counters(session,run,model_calls=1)
        starts = state['turn_starts'][role]
        offset = starts[-state['limits']['history_turns']] if len(starts) >= state['limits']['history_turns'] else 1
        messages = state['messages'][role][:1] + state['messages'][role][offset:]
        self.sessions.append_event(session,run,'member_call',{'member':role,'stage':state['phase'],
            'message_count':len(messages),'tools':[t['function']['name'] for t in tools]})
        try: result = self.model.reply(role, json.loads(_encode(messages)), tools)
        except Exception: raise _Stop('failed','Model request failed; partial observations and usage are retained.') from None
        if not isinstance(result, ModelReply): raise _Stop('failed','Invalid model response.')
        try: raw = json.loads(_encode(result.raw_message))
        except ValueError: raise _Stop('failed','Invalid model message data.') from None
        if (not isinstance(raw,dict) or not isinstance(result.tool_calls,list) or
                any(not isinstance(c,ToolCall) or not isinstance(c.id,str) or not c.id or
                    not isinstance(c.name,str) or not isinstance(c.arguments,dict) for c in result.tool_calls) or
                result.content is not None and not isinstance(result.content,str)):
            raise _Stop('failed','Invalid model response shape.')
        if raw.get('role') != 'assistant' or raw.get('content') != result.content:
            raise _Stop('failed','Model response identity mismatch.')
        native = raw.get('tool_calls') or []
        if not isinstance(native,list): raise _Stop('failed','Invalid native tool call list.')
        if len(native) != len(result.tool_calls) or len({c.id for c in result.tool_calls}) != len(native):
            raise _Stop('failed','Model tool identity mismatch.')
        for item, call in zip(native,result.tool_calls):
            try:
                arguments = parse_tool_arguments(item['function']['arguments'], {'type':'object'})
                if item['type'] != 'function' or item['id'] != call.id or item['function']['name'] != call.name or _encode(arguments) != _encode(call.arguments):
                    raise ValueError()
            except (KeyError,TypeError,ValueError): raise _Stop('failed','Model tool identity mismatch.') from None
        # Newly emitted calls are not checkpoint replay. Apply the same native
        # protocol contract as T10 and reject consumed IDs before persistence.
        try:
            _validate_tool_history(state['messages'][role])
            new_ids = _validate_calls(native) if native else set()
            if not native: _validate_tool_history([raw])
            historical_ids = {call['id'] for row in self.sessions.history(session)
                              for call in row['message'].get('tool_calls',[]) or []}
            if new_ids & historical_ids or any(self.sessions.get_tool_call(session,run,ident) is not None for ident in new_ids):
                raise DeepSeekError('Native call identity was already consumed')
        except (DeepSeekError,KeyError,TypeError):
            raise _Stop('failed','Model tool identity conflicts with valid native history.') from None
        # Raw provider assistant object and original IDs are never reconstructed.
        state['messages'][role].append(raw)
        state.setdefault('_unsaved_messages', []).append(raw)
        tokens = result.usage.get('total_tokens',0) if isinstance(result.usage,dict) else 0
        if type(tokens) is int and tokens >= 0: state['total_tokens'] += tokens
        return result

    def _replan(self, session, run, state, reason, callback):
        state['replans'] += 1
        self._event(session,run,'replan',{'reason':reason,'attempt':state['replans']},callback)
        self._broadcast(state,{'event':'replan','reason':reason})
        state.update(phase='plan',proposal=None,pending_calls=[],pending_index=0)
        self._save(session,run,state)
        if state['replans'] > state['limits']['max_replans_per_step']:
            raise _Stop('failed','Replan budget exhausted; partial observations are retained.')

    def _reject(self, session, run, role, call, error):
        reservation = self.sessions.begin_tool_call(session,run,role,call)
        if reservation['state']=='complete': return ToolResult(**reservation['result'])
        if reservation['state']=='pending': return ToolResult(False,error='tool_call_incomplete')
        result = ToolResult(False,error=error)
        self.sessions.complete_tool_call(session,run,call.id,result)
        return result

    def _tool_observation(self, session, run, state, role, call, result):
        message = {'role':'tool','tool_call_id':call.id,'content':_encode(asdict(result))}
        state['messages'][role].append(message)
        state.setdefault('_unsaved_messages', []).append(message)
        self._broadcast(state,{'event':'observation','member':role,'tool_call_id':call.id,'result':asdict(result)},exclude=role)
        state['artifacts'].extend(result.artifacts)
        if result.ok and isinstance(result.data,dict):
            dataset = result.data.get('dataset_id')
            if dataset and dataset not in state['dataset_ids']: state['dataset_ids'].append(dataset)
            for key,value in result.data.items():
                if key.endswith('_id') and isinstance(value,str) and value.startswith('record:') and value not in state['record_ids']:
                    state['record_ids'].append(value)
            if result.data.get('pending_action_id'): state['pending_action_id'] = result.data['pending_action_id']

    def _loop(self, session, run, state, callback, cancel):
        try:
            while True:
                self._cancel(cancel)
                phase = state['phase']
                if phase == 'plan':
                    if state['steps'] >= state['limits']['max_steps']: raise _Stop('failed','Step budget exhausted; partial observations are retained.')
                    answer = self._model(session,run,state,'reasoning','Propose the next StepProposal from the request and observations.',[],cancel)
                    if answer.tool_calls:
                        state.update(phase='tools',tool_role='reasoning',pending_calls=[asdict(c) for c in answer.tool_calls],
                                     pending_index=0,tool_failed=False,forced_error='reasoning_has_no_tools')
                    else:
                        try:
                            step = StepProposal.from_dict(json.loads(answer.content))
                            if step.member not in self.roles or step.member == 'reasoning': raise ValueError()
                            if step.next_action == 'continue':
                                schemas = self.registry.schemas(step.member)
                                schema = next((t['function']['parameters'] for t in schemas if t['function']['name']==step.tool_name),None)
                                if schema is None: raise ValueError()
                                from services.mas.contracts import validate_arguments
                                validate_arguments(schema,step.arguments)
                            state.update(proposal=asdict(step),phase='review')
                            self._broadcast(state,{'event':'step_proposal','proposal':asdict(step)},exclude='reasoning')
                        except (TypeError,ValueError): self._replan(session,run,state,'Invalid or unpermitted step proposal.',callback)
                    self._save(session,run,state)
                elif phase == 'review':
                    answer = self._model(session,run,state,'leader','Review this StepProposal; return StepReview JSON: '+_encode(state['proposal']),[],cancel)
                    if answer.tool_calls:
                        state.update(phase='tools',tool_role='leader',pending_calls=[asdict(c) for c in answer.tool_calls],
                                     pending_index=0,tool_failed=False,forced_error='review_has_no_tools')
                    else:
                        try: accepted = StepReview.from_dict(json.loads(answer.content)).approved
                        except (TypeError,ValueError): accepted = False
                        if not accepted: self._replan(session,run,state,'Leader review rejected or confidence below 0.8.',callback)
                        else: state['phase']='member'
                    self._save(session,run,state)
                elif phase == 'member':
                    step = state['proposal']; role = step['member'] if step['next_action']=='continue' else 'leader'
                    tools = self.registry.schemas(role) if step['next_action']=='continue' else []
                    answer = self._model(session,run,state,role,
                        'Execute the reviewed step using native tools.' if tools else
                        ('Ask the missing-input question.' if step['next_action']=='ask_user' else 'Give the final answer using actual observations.'),tools,cancel)
                    if answer.tool_calls:
                        state.update(phase='tools',tool_role=role,pending_calls=[asdict(c) for c in answer.tool_calls],
                            pending_index=0,tool_failed=False,forced_error=None if tools else 'answer_has_no_tools')
                        self._save(session,run,state)
                    elif step['next_action'] in ('ask_user','final_answer'):
                        state['steps'] += 1; state.update(phase='plan',proposal=None,replans=0)
                        return self._finish(session,run,state,'needs_input' if step['next_action']=='ask_user' else 'completed',
                                            answer.content or 'No answer was provided.',callback)
                    else: self._replan(session,run,state,'Member did not make the required native tool call.',callback)
                elif phase == 'tools':
                    role=state['tool_role']; proposal=state.get('proposal')
                    while state['pending_index'] < len(state['pending_calls']):
                        self._cancel(cancel)
                        call=ToolCall(**state['pending_calls'][state['pending_index']])
                        reserved = self.sessions.get_tool_call(session,run,call.id)
                        if reserved is None and self.sessions.get_run(session,run)['tool_calls'] >= state['limits']['max_tool_calls']:
                            raise _Stop('failed','Tool call budget exhausted; partial observations are retained.')
                        error=state.get('forced_error')
                        if not error and (proposal is None or call.name != proposal['tool_name'] or _encode(call.arguments) != _encode(proposal['arguments'])):
                            error='tool_not_in_reviewed_step'
                        if state.get('pending_action_id'): error='approval_pending'
                        result = self._reject(session,run,role,call,error) if error else self.registry.invoke(role,call,self._context(session,run,cancel))
                        self._tool_observation(session,run,state,role,call,result)
                        state['pending_index'] += 1; state['tool_failed'] = state['tool_failed'] or not result.ok
                        self._save(session,run,state)
                        if result.error == 'tool_call_incomplete':
                            state['phase']='blocked'
                            raise _Stop('interrupted','A reserved tool call has no durable result; manual recovery is required.')
                    state['pending_calls']=[]; state['pending_index']=0
                    for text in state.pop('deferred_user_inputs',[]): self._accept_input(session,run,state,text)
                    if state.get('pending_action_id'):
                        state['phase']='approval'
                        return self._finish(session,run,state,'awaiting_approval','A specific preview is ready for your application confirmation.',callback)
                    if state['tool_failed']: self._replan(session,run,state,'Tool attempt failed; correct the next step using its observation.',callback)
                    else:
                        state.update(steps=state['steps']+1,replans=0,phase='plan',proposal=None)
                        self._save(session,run,state)
                elif phase == 'blocked':
                    raise _Stop('interrupted','A reserved tool call has no durable result; manual recovery is required.')
                elif phase == 'approval':
                    return self._finish(session,run,state,'awaiting_approval','The original preview is still awaiting application confirmation.',callback)
                else: raise _Stop('failed','Unknown execution checkpoint phase.')
        except _Stop as stop: return self._finish(session,run,state,stop.status,stop.message,callback)
        except (KeyboardInterrupt,SystemExit): return self._finish(session,run,state,'interrupted','Execution interrupted; durable state is available for explicit recovery.',callback)

    def _accept_input(self, session, run, state, text):
        # A recovery request must never split an assistant's native call block
        # from its tool responses, including in historical model contexts.
        if state['phase'] in ('tools','blocked') and state.get('pending_calls'):
            state.setdefault('deferred_user_inputs',[]).append(text)
            return
        state.setdefault('_unsaved_messages',[]).append({'role':'user','content':text})
        for role in self.roles: state['turn_starts'][role].append(len(state['messages'][role]))
        self._broadcast(state,{'event':'user_input','text':text})

    def _interrupted_result(self, session, run):
        if run is None: return RunResult(None,'failed','Session busy or invalid execution state.')
        # Use only the durable checkpoint after an uncertain persistence error;
        # do not overwrite it with an in-memory phase that may not have committed.
        try:
            state=self.sessions.load_checkpoint(session,run).get('orchestration',{})
            current=self.sessions.get_run(session,run)
            if current['status'] in ('completed','failed','cancelled') and state.get('last_result'):
                return RunResult(**state['last_result'])
            if current['status']=='running': self.sessions.pause_run(session,run)
            return RunResult(run,'interrupted','Execution interrupted; resume from the durable checkpoint.',
                state.get('artifacts',[]),state.get('pending_action_id'),self._usage(session,run,state))
        except Exception:
            return RunResult(run,'interrupted','State persistence is unavailable; reopen and inspect the durable checkpoint.')

    def run(self, session_id, user_text, *, on_event=None, cancel_event=None):
        if not isinstance(user_text,str) or not user_text.strip(): return RunResult(None,'failed','A user request is required.')
        run = None
        try:
            with self.sessions.activity(session_id):
                active=self.sessions.active_run(session_id)
                if active:
                    run=active['id']
                    if active['status']=='running': return RunResult(run,'failed','Session already has an active invocation.')
                    state=self.sessions.load_checkpoint(session_id,run).get('orchestration')
                    if state is None: return RunResult(run,'interrupted','No orchestration checkpoint is available.')
                    if not self._compatible(state):
                        return RunResult(run,'failed','Agent phase/roles do not match the durable checkpoint.')
                    if active['status']=='awaiting_approval':
                        return RunResult(run,'awaiting_approval','Use the application confirmation for this preview.',state['artifacts'],state['pending_action_id'],self._usage(session_id,run,state))
                    self.sessions.resume_run(session_id,run)
                    if state.get('terminal_status'):
                        return self._finish(session_id,run,state,state['terminal_status'],state['last_result']['message'],on_event)
                    self._accept_input(session_id,run,state,user_text)
                    if active['status']=='needs_input': state.update(phase='plan',proposal=None)
                else:
                    run=self.sessions.start_run(session_id); state=self._new_state(session_id,run,user_text)
                self._save(session_id,run,state)
                return self._loop(session_id,run,state,on_event,cancel_event)
        except ValueError:
            if run is None: return RunResult(None,'failed','Session busy or invalid execution state.')
            return self._interrupted_result(session_id,run)
        except Exception: return self._interrupted_result(session_id,run)

    def resume(self, session_id, action_id, approved, *, on_event=None, cancel_event=None):
        run=None
        if type(approved) is not bool: return RunResult(None,'failed','A trusted boolean confirmation is required.')
        try:
            with self.sessions.activity(session_id):
                action=self.sessions.load_action(session_id,action_id); run=action['run_id']
                current=self.sessions.get_run(session_id,run)
                state=self.sessions.load_checkpoint(session_id,run).get('orchestration')
                if state is not None and not self._compatible(state):
                    return RunResult(run,'failed','Agent phase/roles do not match the durable checkpoint.')
                if state is None or state.get('pending_action_id') != action_id:
                    # Terminal replay does not resume the model or reset budgets.
                    if state and state.get('resolved_action_id')==action_id and current['status']=='completed':
                        return RunResult(**state['last_result'])
                    return RunResult(run,'failed','Confirmation does not match the pending preview.')
                if current['status']=='running': return RunResult(run,'failed','Session already has an active invocation.')
                self.sessions.resume_run(session_id,run)
                self._cancel(cancel_event)
                result=self.approvals._resolve_owned(session_id,action_id,approved)
                state['artifacts'].extend(result.artifacts)
                self._event(session_id,run,'approval_result',{'action_id':action_id,'result':asdict(result)},on_event)
                self._broadcast(state,{'event':'application_confirmation_result','action_id':action_id,'result':asdict(result)})
                action=self.sessions.load_action(session_id,action_id)
                if action['result'] is None:
                    return self._finish(session_id,run,state,'interrupted',
                        'The original preview remains pending; resolve its binding or explicitly confirm recovery.',on_event)
                state.update(pending_action_id=None,resolved_action_id=action_id,phase='plan',proposal=None,
                             steps=state['steps']+1,replans=0)
                self._save(session_id,run,state)
                return self._loop(session_id,run,state,on_event,cancel_event)
        except _Stop as stop: return self._finish(session_id,run,state,stop.status,stop.message,on_event)
        except ValueError: return RunResult(run,'failed','Session busy or invalid confirmation binding.')
        except (Exception,KeyboardInterrupt,SystemExit):
            return self._interrupted_result(session_id,run)
