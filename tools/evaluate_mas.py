"""Bounded offline backend acceptance; mock model transport, real domain/tools.

No paid API path is enabled. --mode live records an authorization blocker. Local
knowledge models are opt-in via --model-root and never downloaded by this runner.
Expected values remain in the oracle, never in model prompts or scripted replies.
"""
import argparse
from contextlib import ExitStack
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCENARIOS = {'query', 'domain', 'knowledge', 'artifacts', 'approval', 'bad_filter',
             'missing', 'no_evidence', 'map', 'qt'}
AS_OF = '2025-12-31T00:00:00+00:00'
FIXTURES = ROOT/'tests/fixtures/mas'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _write(path, value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _revision():
    def git(*args):
        return subprocess.run(['git',*args],cwd=ROOT,text=True,capture_output=True,check=True).stdout.strip()
    return {'commit':git('rev-parse','HEAD'), 'working_tree_dirty':bool(git('status','--porcelain'))}


def _reply(content=None, calls=()):
    from services.mas.contracts import ModelReply
    raw={'role':'assistant','content':json.dumps(content,ensure_ascii=False) if isinstance(content,dict) else content}
    if calls:
        raw['tool_calls']=[{'id':c.id,'type':'function','function':{'name':c.name,'arguments':json.dumps(c.arguments)}} for c in calls]
    return ModelReply(raw['content'],list(calls),{},'scripted-offline-not-DeepSeek',raw)


class _ScriptedTransport:
    """Evaluation-only protocol fixture; does not assert domain answers."""
    def __init__(self,tasks):
        self.tasks=tasks; self.index=0; self.phase='plan'; self.observations=[]

    def reply(self,role,messages,tools):
        from services.mas.contracts import ToolCall
        if self.phase=='plan':
            if role!='reasoning': raise AssertionError('Expected planning role')
            observed=[]
            for message in messages:
                if message['role']=='user' and '"event":"observation"' in message.get('content',''):
                    observed.append(json.loads(message['content'])['result'])
            self.observations=observed
            self.phase='review'
            final=self.index==len(self.tasks)
            member,tool,args=('leader','',{}) if final else self.tasks[self.index]
            self.arguments=args(self.observations) if callable(args) else args
            return _reply({'title':'Execute bounded acceptance step','member':member,'tool_name':tool,
                'arguments':self.arguments,'expected_result':'Recorded tool evidence',
                'rationale_summary':'Use the registered tool and preserve its actual result',
                'next_action':'final_answer' if final else 'continue'})
        if self.phase=='review':
            if role!='leader': raise AssertionError('Expected review role')
            self.phase='execute'
            return _reply({'accepted':True,'confidence':.9,'feedback':'Use the bounded registered tool'})
        if self.index==len(self.tasks):
            if role!='leader': raise AssertionError('Expected final role')
            return _reply('The tool evidence is recorded. This scripted text is not an engineering conclusion.')
        member,tool,_=self.tasks[self.index]
        if role!=member or tool not in {t['function']['name'] for t in tools}:
            raise AssertionError('Tool role mismatch')
        call=ToolCall('acceptance-native-'+str(self.index),tool,self.arguments)
        self.index+=1; self.phase='plan'
        return _reply(calls=[call])


def _data(observations,index=-1):
    value=observations[index]
    if not value['ok']: raise AssertionError('Required tool failed: '+str(value.get('error')))
    return value['data']


def _tool_results(sessions,sid,run):
    return [json.loads(item['message']['content']) for item in sessions.history(sid,run_id=run)
            if item['message']['role']=='tool']


def _native_pairs(history):
    calls=[]; replies=[]
    for item in history:
        message=item['message']
        calls.extend(c['id'] for c in message.get('tool_calls',[]))
        if message['role']=='tool': replies.append(message['tool_call_id'])
    if calls!=replies or len(set(calls))!=len(calls):
        raise AssertionError('Unpaired or duplicate native tool messages')
    return len(calls)


def _compare(observed,expected):
    errors=[]
    for key,value in expected.items():
        actual=observed.get(key)
        if isinstance(value,float) and type(actual) in (float,int):
            equal=abs(actual-value)<1e-8
        else:
            equal=actual==value
        if not equal: errors.append(f'{key}: expected {value!r}, observed {actual!r}')
    return errors


def _setup_references(sessions,sid,repo):
    from services.infra.prediction import fit_model
    run=sessions.start_run(sid)
    refs={kind:sessions.register_record(sid,run,kind,payload,target_hash=repo.snapshot_hash())
          for kind,payload in [('forecast_model',fit_model([],kind='persistence')),
                               ('cost_catalog',_read(FIXTURES/'cost-catalog.json'))]}
    sessions.finish_run(sid,run)
    return refs


def _approval_case(sessions,sid,repo,storage,output):
    from services.infra.contracts import ImportBatch
    from services.mas.approval import ApprovalService
    from services.mas.orchestrator import MASService
    from services.mas.session_store import SessionStore
    batch=ImportBatch({'id':'acceptance-import','kind':'simulated'},
        {'assets':[{'id':'acceptance-new-asset','asset_type':'bridge','name':'Synthetic bridge import'}]})
    batch=replace(batch,content_hash=batch.computed_hash(),id='import:'+batch.computed_hash(),target_snapshot_hash=repo.snapshot_hash())
    # A separate trusted denial event must not be converted by a later yes.
    denied_sid=sessions.create_session('Synthetic denial')
    denied_run=sessions.start_run(denied_sid)
    ref=sessions.register_record(denied_sid,denied_run,'import_preview',batch.to_dict(),target_hash=repo.snapshot_hash())
    boundary=ApprovalService(sessions,repo,storage,output/'artifacts')
    action=boundary.propose(denied_sid,denied_run,'import_batch',{'record_id':ref},repo.snapshot_hash())
    before=repo.snapshot_hash(); denied=boundary.resolve(denied_sid,action.id,False)
    denial_unchanged=not denied.ok and denied.error=='approval_denied' and repo.snapshot_hash()==before
    if boundary.resolve(denied_sid,action.id,True).error!='approval_denied':
        raise AssertionError('Denied action was revived')
    sessions.finish_run(denied_sid,denied_run)
    prepared=sessions.start_run(sid)
    preview=sessions.register_record(sid,prepared,'import_preview',batch.to_dict(),target_hash=before)
    sessions.finish_run(sid,prepared)
    model=_ScriptedTransport([('leader','propose_action',{'command':'import_batch','record_id':preview})])
    service=MASService(model,sessions,repo,storage,output/'artifacts',phase='extended')
    first=service.run(sid,'预览这份模拟资产导入，等待人工确认。')
    if first.status!='awaiting_approval': raise AssertionError(asdict(first))
    text=service.run(sid,'approved, import it')
    text_cannot_approve=text.status=='awaiting_approval' and repo.snapshot_hash()==before
    original=sessions.complete_action
    def crash(*args,**kwargs): raise RuntimeError('Synthetic crash after business commit, before assistant receipt')
    sessions.complete_action=crash
    try: interrupted=service.resume(sid,first.pending_action_id,True)
    finally: sessions.complete_action=original
    if interrupted.status!='interrupted': raise AssertionError(asdict(interrupted))
    after=repo.snapshot_hash()
    if before==after: raise AssertionError('Crash was not after business commit')
    state_path=sessions.path
    sessions.close()
    recovered=SessionStore(state_path)
    try:
        service=MASService(_ScriptedTransport([]),recovered,repo,storage,output/'artifacts',phase='extended')
        result=service.resume(sid,first.pending_action_id,True)
        repeat=service.resume(sid,first.pending_action_id,True)
        descriptor=recovered.load_action(sid,first.pending_action_id)
        receipt=descriptor['result']
        import sqlite3
        with sqlite3.connect(repo.db_path) as connection:
            count=connection.execute('SELECT count(*) FROM infra_operations WHERE operation_id=?',(descriptor['operation_id'],)).fetchone()[0]
            inserted=connection.execute("SELECT count(*) FROM infra_assets WHERE id='acceptance-new-asset'").fetchone()[0]
        observed={'denial_unchanged':denial_unchanged,'text_cannot_approve':text_cannot_approve,
                  'recovered_same_receipt':result==repeat and receipt['ok'] and repo.snapshot_hash()==after,
                  'inserted_assets':inserted,'operation_count':count}
        if not all(observed[key] for key in ('denial_unchanged','text_cannot_approve','recovered_same_receipt')):
            raise AssertionError(observed)
        evidence={'initial':asdict(first),'untrusted_text':asdict(text),'interrupted':asdict(interrupted),
                  'recovered':asdict(result),'repeat':asdict(repeat),'action':descriptor}
        _write(output/'approval-recovery.json',evidence)
        return result,observed,recovered.history(sid,run_id=result.run_id),recovered.events(sid,result.run_id)
    finally: recovered.close()


class _ExternalBlock(Exception):
    """A verified missing runtime prerequisite, not a passed fallback."""


def _require_real_retrieval(ingest, diagnostics):
    if (ingest.get('dense_indexed') is not True or ingest.get('degradation')
            or not diagnostics.get('embedding_signature') or not diagnostics.get('reranker_signature')
            or diagnostics.get('retrieval_mode') != 'hybrid_reranked'
            or diagnostics.get('degradation') or diagnostics.get('backend_errors')
            or not diagnostics.get('dense') or not diagnostics.get('rerank')):
        raise ValueError('C3 real-model inference was degraded or incomplete; lexical fallback is not real local-model acceptance')


def run_case(case: dict, *, mode: str, output_dir=None, model_root=None) -> dict:
    """Run one isolated synthetic case; optional local-model C3, never paid HTTP."""
    if mode not in ('mock','live'): raise ValueError('mode must be mock or live')
    if not isinstance(case,dict) or case.get('scenario') not in SCENARIOS:
        raise ValueError('Unknown acceptance scenario')
    started=time.perf_counter(); scenario=case['scenario']
    result={'case_id':case['case_id'],'attempt_id':uuid4().hex,**_revision(),'mode':mode,
        'model':'scripted-offline-not-DeepSeek' if mode=='mock' else None,
        'request_ids':[],'usage':{},'latency':0.0,'data_hash':_sha(FIXTURES/'physical-survey.json'),
        'sources':[{'kind':'simulated','file':'tests/fixtures/mas/physical-survey.json','sha256':_sha(FIXTURES/'physical-survey.json')}],
        'artifacts':[],'failure_reason':None,'status':'failed','live_http_calls':0,
        'native_tool_pairs':0,'observed':{},'business_unchanged':None,
        'code_hashes':{str(p.relative_to(ROOT)):_sha(p) for p in [Path(__file__).resolve(),
            ROOT/'services/mas/orchestrator.py',ROOT/'services/mas/business_tools.py',
            ROOT/'services/mas/approval.py',ROOT/'services/mas/knowledge.py',ROOT/'services/mas/artifacts.py']}}
    if mode=='live':
        result.update(status='blocked_unauthorized',failure_reason='Paid DeepSeek live acceptance is not authorized; no API client was called.')
        return result
    if scenario in ('map','qt'):
        result.update(status='blocked_external',failure_reason='Qt/frontend upgrade and map UI are deferred; no GUI acceptance was run.')
        return result
    if scenario in ('knowledge','no_evidence') and model_root is None:
        result.update(status='blocked_external',failure_reason='Real local knowledge models require explicit --model-root and their verified runtime; no mock RAG pass is substituted.')
        return result
    output=Path(output_dir) if output_dir else Path(tempfile.mkdtemp(prefix='mas-acceptance-artifacts-'))
    output.mkdir(parents=True,exist_ok=True)
    # Do not overwrite evidence from a previous run.
    if any((output/name).exists() for name in ('native-audit.json','case-result.json')):
        raise ValueError('Use a fresh output directory to retain all attempts')
    os.environ.setdefault('HF_HUB_OFFLINE','1'); os.environ.setdefault('TRANSFORMERS_OFFLINE','1')
    try:
        from services.infra.contracts import ImportBatch, content_hash
        from services.infra.repository import InfraRepository
        from services.mas.orchestrator import MASService
        from services.mas.session_store import SessionStore
        from services.storage import LocalStorage
        with tempfile.TemporaryDirectory(prefix='mas-acceptance-business-') as directory, ExitStack() as cleanup:
            path=Path(directory); storage=LocalStorage(path/'business.db'); cleanup.callback(storage.close)
            repo=InfraRepository(storage.db_path); repo.migrate()
            fixture=_read(FIXTURES/'physical-survey.json')
            if scenario=='missing':
                fixture['entities']['observations']=[]
                for inspection in fixture['entities']['inspections']: inspection.pop('survey_metadata_json',None)
            result['data_hash']=content_hash(fixture)
            result['data_hash_basis']='canonical actual ImportBatch, including scenario transformation'
            _write(output/'actual-input.json',fixture)
            repo.apply_import(ImportBatch(**fixture),operation_id='acceptance-setup',expected_hash=repo.snapshot_hash())
            before=repo.snapshot_hash()
            sessions=SessionStore(path/'assistant.db'); cleanup.callback(sessions.close)
            sid=sessions.create_session('Bounded synthetic backend acceptance')
            knowledge=None
            if scenario in ('knowledge','no_evidence'):
                from services.mas.knowledge import KnowledgeService
                knowledge=KnowledgeService(path/'knowledge',model_root=Path(model_root)); cleanup.callback(knowledge.close)
                source=ROOT/'docs/mas/evidence/jtg5210-2018-verified-excerpts.json'
                metadata=_read(ROOT/'docs/mas/evidence/jtg5210-2018-excerpts-metadata.json')
                runtime={'embedding_signature':knowledge.backend.embedding_signature,
                    'reranker_signature':knowledge.backend.reranker_signature,
                    'errors':dict(knowledge.backend.errors)}
                _write(output/'knowledge-runtime.json',runtime)
                if not runtime['embedding_signature'] or not runtime['reranker_signature'] or runtime['errors']:
                    raise _ExternalBlock('Required verified embedding/reranker model runtime is unavailable or corrupt; see knowledge-runtime.json')
                ingest=knowledge.ingest(source,metadata=metadata)
                _write(output/'knowledge-ingest.json',ingest)
                result['sources'].append({'kind':'official_pdf_manual_transcription','file':str(source.relative_to(ROOT)),
                    'sha256':_sha(source),'source_document_hash':metadata['source_document_hash'],'source_uri':metadata['source_uri']})
            if scenario=='approval':
                run,observed,history,events=_approval_case(sessions,sid,repo,storage,output)
                result['observed']=observed
            else:
                refs=_setup_references(sessions,sid,repo) if scenario in ('domain','missing') else {}
                assess={'component_id':'c','as_of':AS_OF,'standard_id':'JTG 5210-2018','metrics':['PCI','RQI']}
                if scenario=='query':
                    tasks=[('sql','query_data',{'entity':'observations','filters':{'metric_code':'iri'},
                        'aggregates':{'n':{'function':'count','field':'*'},'total':{'function':'sum','field':'value'},'average':{'function':'avg','field':'value'}},'limit':1})]
                elif scenario=='bad_filter':
                    tasks=[('sql','query_data',{'entity':'observations','filters':{'nonexistent_column':'x'}})]
                elif scenario in ('domain','missing'):
                    tasks=[('analysis','assess_condition',assess)]
                    if scenario=='domain': tasks.append(('analysis','predict_condition',{'component_id':'c','origin_time':AS_OF,'horizon_months':12,'model_id':refs['forecast_model']}))
                    tasks.append(('analysis','propose_maintenance',lambda values:{'assessment_ids':[_data(values,0)['record_id']],
                        'forecast_ids':[_data(values,1)['record_id']] if scenario=='domain' else [],'catalog_id':refs['cost_catalog'],'budget':2000}))
                elif scenario in ('knowledge','no_evidence'):
                    tasks=[('document','search_knowledge',{'query':case['prompt'],'filters':{'standard_id':'JTG 5210-2018','edition':'2018'}})]
                else:
                    tasks=[('sql','query_data',{'entity':'observations','filters':{'metric_code':'iri'},'limit':1}),
                        ('visualization','render_chart',lambda values:{'dataset_id':_data(values,0)['dataset_id'],
                            'spec':{'type':'bar','x':'metric_code','y':'value','aggregation':'sum','title':'模拟 IRI 总量（仅链路验收）'}}),
                        ('document','write_report',lambda values:{'title':'模拟后端验收报告','source_ids':[_data(values,0)['dataset_id'],_data(values,1)['artifact_id']],
                            'sections':[{'title':'验收范围','text':'仅验证模拟数据链、图表与来源，不能作为工程结论。'}]})]
                service=MASService(_ScriptedTransport(tasks),sessions,repo,storage,output/'artifacts',phase='extended',knowledge=knowledge)
                run=service.run(sid,case['prompt'])
                history=sessions.history(sid,run_id=run.run_id); events=sessions.events(sid,run.run_id)
                _write(output/'native-audit.json',history); _write(output/'events.json',events)
                tools=_tool_results(sessions,sid,run.run_id)
                _write(output/'tool-results.json',tools)
                if scenario=='query':
                    value=tools[0]['data']['rows'][0]
                    result['observed']={'count':value['n'],'sum':value['total'],'mean':value['average']}
                elif scenario=='bad_filter':
                    result['observed']={'tool_ok':tools[0]['ok'],'tool_error':tools[0]['error']}
                elif scenario in ('domain','missing'):
                    value=tools[0]['data']; result['observed']={'assessment_status':value['status']}
                    if scenario=='domain':
                        candidate=tools[2]['data']['candidates'][0]
                        result['observed'].update(pci=value['metrics']['PCI']['value'],pci_dr_percent=value['metrics']['PCI']['dr_percent'],
                            pci_grade=value['metrics']['PCI']['grade'],rqi=value['metrics']['RQI']['value'],forecast_value=tools[1]['data']['values'][0]['value'],
                            candidate_cost=candidate['cost'],action_costs={a['action']:a['estimated_cost'] for a in candidate['actions']})
                    else:
                        result['observed']['candidate_count']=len(tools[1]['data']['candidates'])
                        if not value['missing_inputs']: raise AssertionError('Missing-data explanation absent')
                elif scenario in ('knowledge','no_evidence'):
                    data=tools[0]['data']
                    _require_real_retrieval(ingest,data['diagnostics'])
                    result['observed']={'evidence_status':data['evidence_status'],'matches':data['matches']}
                    if scenario=='knowledge':
                        # Match the independent oracle against actual retrieved sources,
                        # never against the final scripted answer.
                        expected=case['expected']
                        matching=[m for m in data['matches'] if expected['text_contains'] in m['text']]
                        if not matching: raise AssertionError('Expected source witness was not retrieved')
                        witness=matching[0]
                        result['observed']={key:witness.get(key) for key in ('standard_id','edition','page','source_document_hash')}
                        result['observed']['text_contains']=expected['text_contains'] if expected['text_contains'] in witness['text'] else None
                else:
                    records=[sessions.resolve_reference(sid,run.run_id,ident) for ident in sessions.available_references(sid)]
                    chart=next(r for r in records if r['kind']=='artifact' and r['payload']['artifact']['kind']=='chart')
                    receipt=_read(output/'artifacts'/chart['payload']['receipt_path'])
                    reports=[r for r in records if r['kind']=='artifact' and r['payload']['artifact']['kind'] in ('markdown','text')]
                    report_files=sum(1 for r in reports for name in r['payload']['files'] if Path(name).suffix in ('.md','.txt'))
                    result['observed']={'source_rows':receipt['source_row_count'],'chart_values':receipt['data']['values'],
                        'chart_labels':receipt['data']['labels'],'report_files':report_files}
                    for record in [chart,*reports]:
                        for name,digest in record['payload']['files'].items():
                            file=output/'artifacts'/name
                            if _sha(file)!=digest: raise AssertionError('Artifact hash mismatch')
                            result['artifacts'].append({'path':str(file.resolve()),'sha256':digest})
                records=[sessions.resolve_reference(sid,run.run_id,ident) for ident in sessions.available_references(sid)]
                _write(output/'source-records.json',records)
            _write(output/'native-audit.json',history); _write(output/'events.json',events)
            result.update(native_tool_pairs=_native_pairs(history),usage=run.usage,
                business_unchanged=repo.snapshot_hash()==before,run_status=run.status)
            if run.status!='completed': raise AssertionError('Orchestrator did not complete: '+run.status)
            if scenario!='approval' and not result['business_unchanged']: raise AssertionError('Read-only case changed business data')
            differences=_compare(result['observed'],case['expected'])
            result.update(status='failed' if differences else 'passed',failure_reason='; '.join(differences) or None)
    except _ExternalBlock as exc:
        result.update(status='blocked_external',failure_reason=str(exc))
    except Exception as exc:
        result.update(status='failed',failure_reason=type(exc).__name__+': '+str(exc))
    result['latency']=round(time.perf_counter()-started,6)
    _write(output/'case-result.json',result)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=('mock','live'),default='mock')
    parser.add_argument('--max-http-calls',type=int,default=40,help='Recorded upper limit only; live mode remains unauthorized')
    parser.add_argument('--model-root',type=Path)
    parser.add_argument('--legacy-site-packages',type=Path,help='Explicit existing cv2 dependency fallback; not a clean-install claim')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args(argv)
    if not 0<=args.max_http_calls<=40: parser.error('--max-http-calls must be 0..40')
    if args.legacy_site_packages:
        if not args.legacy_site_packages.is_dir(): parser.error('Legacy dependency path does not exist')
        sys.path.append(str(args.legacy_site_packages.resolve()))
    output=args.output or ROOT/'.runtime'/('acceptance-'+uuid4().hex)
    output.mkdir(parents=True,exist_ok=True)
    if (output/'results.json').exists(): parser.error('Use a new output directory to preserve earlier attempts')
    os.environ.setdefault('MPLCONFIGDIR',str(output/'runtime-cache'/'matplotlib'))
    os.environ.setdefault('XDG_CACHE_HOME',str(output/'runtime-cache'))
    records=[]
    for case in _read(FIXTURES/'cases.json')['cases']:
        for attempt in range(case.get('repeat',1)):
            record=run_case(case,mode=args.mode,output_dir=output/(case['case_id']+'-'+str(attempt+1)),model_root=args.model_root)
            record['attempt']=attempt+1; records.append(record)
    summary={'scope':'Bounded backend; mock LLM transport, synthetic business inputs; optional real local retrieval',
        'passed':sum(r['status']=='passed' for r in records),'failed':sum(r['status']=='failed' for r in records),
        'blocked':sum(r['status'].startswith('blocked') for r in records),'live_http_calls':0,
        'full_project_passed':False,'results_path':str((output/'results.json').resolve()),
        'runtime':{'python':sys.executable,'legacy_dependency_fallback':str(args.legacy_site_packages) if args.legacy_site_packages else None}}
    _write(output/'results.json',{'summary':summary,'results':records})
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 1 if summary['failed'] else (2 if args.mode=='live' else 0)


if __name__=='__main__':
    raise SystemExit(main())
