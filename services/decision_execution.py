"""Four explicit confirmed application commands, with transactional receipts.

This module is a TRUSTED APPLICATION SERVICE, not an Agent-callable tool. Callers
must resolve locally registered, owner/session-checked snapshots and obtain the
operator's confirmation. T12 supplies that UI-event boundary. These functions
still revalidate complete results, ownership, budgets and live business hashes.
File exports and SQLite cannot share an atomic commit: pending_export has no
approval; committed includes durable business writes; ambiguous evidence is
needs_review and is never unconditionally reissued.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile

from services.dispatch_order import export_dispatch_order
from services.infra import schema
from services.infra.contracts import ImportBatch, canonical_json, content_hash
from services.infra.repository import InfraRepository


def _identity(operation_id,expected_hash):
    if not isinstance(operation_id,str) or not operation_id.strip(): raise ValueError('operation_id is required')
    if not isinstance(expected_hash,str) or len(expected_hash)!=64 or any(c not in '0123456789abcdef' for c in expected_hash):
        raise ValueError('expected_hash must be a SHA256 target snapshot')


def _operation(conn, operation_id, payload_hash):
    row=conn.execute('SELECT * FROM infra_operations WHERE operation_id=?',(operation_id,)).fetchone()
    if row is None: return None
    if row['command']!='dispatch_legacy_plan' or row['payload_hash']!=payload_hash:
        raise ValueError('operation_id conflict with different command, payload or destination')
    receipt=json.loads(row['receipt_json'])
    try:
        original_hash=content_hash({'plan':receipt['plan'],'inspections':receipt['inspections'],
            'output_dir':receipt['output_dir'],'expected_hash':receipt['expected_hash']})
        plan=receipt['plan']; decision=receipt['decision']
        fields=('plan_id','plan_name','linked_inspection_ids','estimated_cost','risk_reduction','priority')
        valid=(receipt['operation_id']==operation_id and receipt['state']==row['state'] and
            original_hash==payload_hash and canonical_json({name:decision[name] for name in fields})==canonical_json({name:plan[name] for name in fields}) and
            decision['id']=='决策'+hashlib.sha256(operation_id.encode('utf-8')).hexdigest()[:32])
        datetime.strptime(decision['created_at'],'%Y-%m-%d %H:%M:%S')
    except (KeyError,TypeError,ValueError):
        valid=False
    if not valid:
        if not isinstance(receipt,dict): receipt={'operation_id':operation_id}
        return _review(conn,operation_id,receipt,'Persisted dispatch descriptor is inconsistent; manual review required')
    return receipt


def _artifact_problem(manifest, *, allow_missing=False):
    if not manifest: return 'Export manifest is missing'
    for item in manifest:
        path=Path(item['path'])
        try:
            if not path.exists() and allow_missing: continue
            if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:
                return 'Export artifact differs from the stored manifest'
        except OSError:
            return 'Export artifact is missing or unreadable'
    return None


def _review(conn, operation_id, receipt, reason):
    receipt={**receipt,'state':'needs_review','reason':reason}
    conn.execute("UPDATE infra_operations SET state='needs_review',receipt_json=? WHERE operation_id=?",
                 (canonical_json(receipt),operation_id)); conn.commit()
    return receipt


def _validate_plan(storage,conn,plan,inspections):
    from services.decision_support import generate_maintenance_plans
    snapshot=storage._decision_snapshot(conn)
    plans=generate_maintenance_plans(snapshot['inspections'],snapshot['settings']['monthly_budget'])
    if not isinstance(plan,dict) or not plan.get('linked_inspection_ids') or not any(canonical_json(plan)==canonical_json(p) for p in plans):
        raise ValueError('Plan differs from current records, budget or legacy formulas')
    ids=plan['linked_inspection_ids']
    linked=[r for r in snapshot['inspections'] if r['id'] in set(ids)]
    if len(ids)!=len(set(ids)) or len(linked)!=len(ids):
        raise ValueError('Plan linked records are missing or no longer new')
    if not isinstance(inspections,list) or canonical_json(sorted(inspections,key=canonical_json))!=canonical_json(sorted(linked,key=canonical_json)):
        raise ValueError('Inspection snapshot is partial, forged or no longer current')


def _committed_or_review(conn, operation_id, receipt):
    if receipt['state']=='needs_review': conn.commit(); return receipt
    problem=_artifact_problem(receipt.get('manifest'))
    if problem: return _review(conn,operation_id,receipt,problem)
    conn.commit(); return receipt


def _stage_exports(pending,plan,inspections,destination,stage):
    generated=export_dispatch_order(pending['decision'],plan,inspections,stage)
    manifest=[]
    for field in ('dispatch_text_path','dispatch_csv_path'):
        path=Path(generated[field]); final=destination/path.name
        with path.open('rb') as stream: os.fsync(stream.fileno())
        manifest.append({'field':field,'path':str(final),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    return generated,manifest


def _publish_exports(generated,manifest,destination):
    # Recovery can finish a partially published pair, but never overwrite a
    # conflicting artifact. Files are durable before formal approval is committed.
    for item in manifest:
        target=Path(item['path'])
        if target.exists(): continue
        os.replace(generated[item['field']],target)
    if os.name=='posix':
        descriptor=os.open(destination,os.O_RDONLY)
        try: os.fsync(descriptor)
        finally: os.close(descriptor)


def _commit_dispatch(storage,plan,inspections,*,operation_id,payload_hash,expected_hash):
    """One business transaction: decision, every linked status and final receipt."""
    with storage._lock, schema.connect(storage.db_path) as conn:
        conn.execute('BEGIN IMMEDIATE'); InfraRepository._require_schema(conn)
        pending=_operation(conn,operation_id,payload_hash)
        if pending is None: raise ValueError('Pending dispatch receipt is missing')
        if pending['state']!='pending_export': return _committed_or_review(conn,operation_id,pending)
        repo=InfraRepository(storage.db_path)
        if repo._snapshot_hash(conn)!=expected_hash:
            return _review(conn,operation_id,pending,'Stale target snapshot; redisplay and confirm again')
        try: _validate_plan(storage,conn,plan,inspections)
        except ValueError as exc: return _review(conn,operation_id,pending,str(exc))
        problem=_artifact_problem(pending.get('manifest'))
        if problem: return _review(conn,operation_id,pending,problem)
        decision=deepcopy(pending['decision'])
        for item in pending['manifest']: decision[item['field']]=item['path']
        names=('id','plan_id','plan_name','linked_inspection_ids','estimated_cost','risk_reduction',
               'priority','dispatch_text_path','dispatch_csv_path','created_at')
        row={**decision,'linked_inspection_ids':storage._to_json_text(decision['linked_inspection_ids'])}
        conn.execute('INSERT INTO decisions ('+','.join(names)+') VALUES ('+','.join('?' for _ in names)+')',
                     [row[name] for name in names])
        ids=plan['linked_inspection_ids']
        cursor=conn.execute("UPDATE inspections SET status='approved' WHERE status='new' AND id IN ("+','.join('?' for _ in ids)+')',ids)
        if cursor.rowcount!=len(ids): raise ValueError('Linked inspection status changed')
        receipt={**pending,'state':'committed','decision':decision,'affected_count':cursor.rowcount}
        conn.execute("UPDATE infra_operations SET state='committed',receipt_json=? WHERE operation_id=?",
                     (canonical_json(receipt),operation_id)); conn.commit()
        return receipt


def issue_plan(storage,plan: dict,inspections: list[dict],output_dir: Path,*,operation_id: str,expected_hash: str) -> dict:
    """Shared Tk/assistant dispatch, for an already confirmed displayed snapshot.

    A durable reservation stores the original decision/time, target hash and
    destination before touching files. Retry of the same operation can finish
    safe exports and commit once. Changing any bound input rejects the retry.
    """
    _identity(operation_id,expected_hash)
    try: frozen=json.loads(canonical_json({'plan':plan,'inspections':inspections}))
    except (TypeError,ValueError) as exc: raise ValueError('Plan snapshot must be finite JSON') from exc
    plan,inspections=frozen['plan'],frozen['inspections']
    destination=Path(output_dir).resolve()
    payload_hash=content_hash({'plan':plan,'inspections':inspections,'output_dir':str(destination),'expected_hash':expected_hash})
    with storage._lock,schema.connect(storage.db_path) as conn:
        conn.execute('BEGIN IMMEDIATE'); InfraRepository._require_schema(conn)
        pending=_operation(conn,operation_id,payload_hash)
        if pending is not None and pending['state']!='pending_export':
            return _committed_or_review(conn,operation_id,pending)
        if InfraRepository(storage.db_path)._snapshot_hash(conn)!=expected_hash:
            if pending is not None: return _review(conn,operation_id,pending,'Stale target snapshot; redisplay and confirm again')
            raise ValueError('Stale target snapshot; redisplay and confirm again')
        _validate_plan(storage,conn,plan,inspections)
        if pending is None:
            decision={'id':'决策'+hashlib.sha256(operation_id.encode('utf-8')).hexdigest()[:32],
                'plan_id':plan['plan_id'],'plan_name':plan['plan_name'],'linked_inspection_ids':plan['linked_inspection_ids'],
                'estimated_cost':plan['estimated_cost'],'risk_reduction':plan['risk_reduction'],'priority':plan['priority'],
                'created_at':datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
            pending={'state':'pending_export','operation_id':operation_id,'decision':decision,
                'expected_hash':expected_hash,'output_dir':str(destination),'plan':plan,'inspections':inspections,'manifest':[]}
            conn.execute('INSERT INTO infra_operations VALUES(?,?,?,?,?,?)',
                (operation_id,'dispatch_legacy_plan',payload_hash,'pending_export',canonical_json(pending),schema.now_text()))
        conn.commit()
    destination.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.pending-dispatch-',dir=destination) as directory:
        generated,manifest=_stage_exports(pending,plan,inspections,destination,Path(directory))
        with storage._lock,schema.connect(storage.db_path) as conn:
            conn.execute('BEGIN IMMEDIATE'); current=_operation(conn,operation_id,payload_hash)
            if current is None: raise ValueError('Pending dispatch disappeared')
            if current['state']!='pending_export': return _committed_or_review(conn,operation_id,current)
            if InfraRepository(storage.db_path)._snapshot_hash(conn)!=expected_hash:
                return _review(conn,operation_id,current,'Stale target snapshot; redisplay and confirm again')
            if current.get('manifest') and current['manifest']!=manifest:
                return _review(conn,operation_id,current,'Export regenerated differently from the persisted manifest')
            problem=_artifact_problem(manifest,allow_missing=True)
            if problem: return _review(conn,operation_id,current,problem)
            current={**current,'manifest':manifest}
            conn.execute('UPDATE infra_operations SET receipt_json=? WHERE operation_id=?',
                         (canonical_json(current),operation_id)); conn.commit()
        _publish_exports(generated,manifest,destination)
    return _commit_dispatch(storage,plan,inspections,operation_id=operation_id,payload_hash=payload_hash,expected_hash=expected_hash)


def execute_confirmed(command: str,payload: dict,*,operation_id: str,expected_hash: str,
                      repo: InfraRepository,storage,output_dir: Path) -> dict:
    """Trusted resolved-snapshot boundary; exactly four branches, no registry.

    Authorization and owner/session snapshot lookup belong to the application
    caller. An LLM/tool registry must never expose this callable directly.
    """
    _identity(operation_id,expected_hash)
    if Path(repo.db_path).resolve()!=Path(storage.db_path).resolve():
        raise ValueError('Repository and legacy storage must use the same business database')
    if not isinstance(payload,dict): raise ValueError('Resolved command payload must be an object')
    try: payload=json.loads(canonical_json(payload))
    except (TypeError,ValueError) as exc: raise ValueError('Resolved payload must be finite JSON') from exc
    if command=='dispatch_legacy_plan':
        if set(payload)!={'plan','inspections'}: raise ValueError('Dispatch requires plan and inspection snapshots only')
        return issue_plan(storage,payload['plan'],payload['inspections'],output_dir,operation_id=operation_id,expected_hash=expected_hash)
    if command=='save_analysis':
        if set(payload)!={'assessments','forecasts'}: raise ValueError('Save analysis requires complete basis snapshots only')
        return repo.save_analysis(payload['assessments'],payload['forecasts'],operation_id=operation_id,expected_hash=expected_hash)
    if command=='approve_maintenance':
        if set(payload)!={'candidate','assessments','forecasts'}: raise ValueError('Approval requires candidate and complete basis snapshots only')
        return repo.approve_maintenance(payload['candidate'],payload['assessments'],payload['forecasts'],operation_id=operation_id,expected_hash=expected_hash)
    if command=='import_batch':
        if set(payload)!={'batch','content_hash'}: raise ValueError('Import requires a preview batch and content hash only')
        try: batch=ImportBatch(**payload['batch'])
        except (TypeError,ValueError) as exc: raise ValueError('Invalid import preview') from exc
        if not batch.id or batch.content_hash!=batch.computed_hash() or payload['content_hash']!=batch.content_hash:
            raise ValueError('Import requires an intact registered preview and content hash')
        if batch.target_snapshot_hash!=expected_hash:
            raise ValueError('Import target snapshot mismatch')
        receipt=repo.apply_import(batch,operation_id=operation_id,expected_hash=expected_hash,
            confirmation_hash=content_hash({'payload':payload,'expected_hash':expected_hash}))
        return {'state':'committed',**receipt.to_dict()}
    raise ValueError('Unknown confirmed command')
