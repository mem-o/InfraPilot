"""Seven explicit read/calculation tools. No SQL/Python execution or formal writes.

Model output contains previews and metadata. Complete evidence and original
business hashes live in the separate SessionStore for future trusted resolution.
The established domain services run against a short-lived, consistent read-only
backup, so their independent read connections share one captured business state.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from services.decision_support import generate_maintenance_plans
from services.infra import schema as infra_schema
from services.infra.assessment import assess_condition
from services.infra.contracts import AssessmentResult, ForecastResult, QuerySpec, content_hash
from services.infra.maintenance import propose_maintenance
from services.infra.prediction import predict_condition
from services.infra.repository import InfraRepository, ENTITY_TABLES, _quote
from services.mas.contracts import ToolResult

PREVIEW_LIMIT = 100
# Operation receipts and application settings are intentionally not queryable.
ENTITIES = tuple(name for name in ENTITY_TABLES if name != 'operations')
LEGACY_ENTITIES = ('inspections', 'decisions')


def _object(properties=None, required=(), **extra):
    return {'type': 'object', 'properties': properties or {}, 'required': list(required),
            'additionalProperties': False, **extra}


_TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 256}
_SCALAR = {'type': ['string', 'number', 'boolean', 'null']}
_CONDITION = _object({**{op: _SCALAR for op in ('eq', 'ne', 'lt', 'lte', 'gt', 'gte')},
                     'in': {'type': 'array', 'items': _SCALAR, 'maxItems': 10000},
                     'is_null': {'type': 'boolean'}})
_FILTERS = {'type': 'object', 'additionalProperties': {'anyOf': [_SCALAR, _CONDITION]}}
_NAMES = {'type': 'array', 'items': _TEXT, 'maxItems': 100}
_IDS = {'type': 'array', 'items': _TEXT, 'maxItems': 100}
_LIMIT = {'type': 'integer', 'minimum': 0, 'maximum': PREVIEW_LIMIT}

QUERY_SCHEMA = _object({
    'entity': {'type': 'string', 'enum': list(ENTITIES)}, 'filters': _FILTERS,
    'group_by': _NAMES, 'order_by': _NAMES, 'limit': _LIMIT,
    'aggregates': {'type': 'object', 'additionalProperties': _object({
        'function': {'type': 'string', 'enum': ['count', 'sum', 'avg', 'min', 'max']},
        'field': _TEXT}, ['function', 'field'])},
}, ['entity'], description='Read whitelisted infrastructure data; statistics cover the full filter, rows are a preview.')
LEGACY_QUERY_SCHEMA = _object({
    'entity': {'type': 'string', 'enum': list(LEGACY_ENTITIES)}, 'filters': _FILTERS,
    'order_by': _NAMES, 'limit': _LIMIT,
}, ['entity'], description='Read legacy inspections or decisions without settings, migrations or business writes.')


def _check_context(context):
    state_path = context.sessions.path.resolve()
    paths = [Path(service.db_path).resolve() for service in (context.repo, context.legacy_storage) if service is not None]
    if not paths or any(path == state_path for path in paths) or len(set(paths)) != 1:
        raise ValueError('Business services require one database separate from assistant state')


@contextmanager
def _frozen_repository(context):
    _check_context(context)
    with tempfile.TemporaryDirectory(prefix='mas-read-') as directory:
        path = Path(directory) / 'snapshot.sqlite3'
        with infra_schema.connect(context.repo.db_path, read_only=True) as source:
            source.execute('BEGIN')
            # This first read fixes the source snapshot; backup honors the same
            # read transaction, even when another connection commits under WAL.
            target_hash = context.repo._snapshot_hash(source)
            destination = sqlite3.connect(path)
            try:
                source.backup(destination)
            finally:
                destination.close()
        yield InfraRepository(path), target_hash


def _statistics(rows, info):
    result = {}
    for name, column in info.items():
        if column['type'].upper() not in ('REAL', 'INTEGER'):
            continue
        values = [r[name] for r in rows if r[name] is not None]
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
            raise ValueError('Nonfinite numeric business data')
        try:
            total = math.fsum(values)
        except OverflowError:
            total = None
        result[name] = {'count': len(values), 'null_count': len(rows) - len(values),
                        'sum': total, 'sum_status': 'overflow' if total is None else 'complete',
                        'mean': math.fsum(v / len(values) for v in values) if values else None,
                        'min': min(values) if values else None, 'max': max(values) if values else None}
    return result


def _model_rows(rows):
    """Opaque embedded payloads stay local, even when selected via an alias."""
    result = []
    for row in rows:
        preview = {}
        for name, value in row.items():
            projected = value
            if isinstance(value, str):
                opaque = name.endswith('_json') or name == 'units_description'
                structured = False
                if opaque or value.lstrip().startswith(('{', '[')):
                    try:
                        structured = isinstance(json.loads(value), (dict, list))
                    except (TypeError, ValueError):
                        pass
                if opaque or structured or len(value) > 512:
                    projected = {'kind': 'stored_json' if structured else 'stored_text',
                                 'characters': len(value), 'content_hash': content_hash(value)}
            preview[name] = projected
        result.append(preview)
    return result


def _save_dataset(context, snapshot, full_rows, query, statistics, target_hash, result_rows):
    payload = {'snapshot': snapshot, 'full_rows': full_rows, 'result_rows': result_rows,
               'query': query, 'statistics': statistics}
    ident = context.sessions.save_dataset(context.session_id, context.run_id, payload,
        target_hash=target_hash, tool_call_id=context.tool_call_id)
    output = {k: v for k, v in snapshot.items() if k != 'id'}
    output.update(dataset_id=ident, statistics=statistics, rows=_model_rows(snapshot['rows']), result_count=len(result_rows))
    return ToolResult(True, output)


def _describe_data(arguments, context):
    _check_context(context)
    with infra_schema.connect(context.repo.db_path, read_only=True) as conn:
        conn.execute('BEGIN')
        context.repo._require_schema(conn)
        entities = {name: [{'name': field, 'type': item['type']} for field, item in context.repo._info(conn, name).items()]
                    for name in ENTITIES}
    return ToolResult(True, {'entities': entities, 'legacy_entities': list(LEGACY_ENTITIES),
        'preview_limit': PREVIEW_LIMIT, 'statistics_scope': 'complete filtered rows'})


def _complete_query_rows(conn, spec, info, table, where, parameters):
    """Uncapped result from a QuerySpec already validated by InfraRepository."""
    grouped = bool(spec.group_by or spec.aggregates)
    selections = ['t.' + _quote(name) for name in spec.group_by]
    for alias, aggregate in spec.aggregates.items():
        field = aggregate['field']
        argument = '*' if field == '*' else 't.' + _quote(field)
        selections.append(aggregate['function'].upper() + '(' + argument + ') AS ' + _quote(alias))
    select = ','.join(selections) if grouped else 't.*'
    grouping = ' GROUP BY ' + ','.join('t.' + _quote(name) for name in spec.group_by) if spec.group_by else ''
    orders, ordered = [], set()
    for term in spec.order_by:
        name = term[1:] if term.startswith('-') else term
        orders.append(_quote(name) + (' DESC' if term.startswith('-') else ' ASC'))
        ordered.add(name)
    keys = spec.group_by if grouped else InfraRepository._key(info) or list(info)
    orders.extend(_quote(name) + ' ASC' for name in keys if name not in ordered)
    ordering = ' ORDER BY ' + ','.join(orders) if orders else ''
    return [dict(r) for r in conn.execute(f'SELECT {select} FROM {_quote(table)} t{where}{grouping}{ordering}', parameters)]


def _query_data(arguments, context):
    # Registry validation accepts integral JSON numbers; retain its raw audit
    # while adapting only this validated parameter to the domain's Python type.
    arguments = {**arguments, 'limit': int(arguments.get('limit', PREVIEW_LIMIT))}
    spec = QuerySpec(**arguments)
    with _frozen_repository(context) as (repo, target_hash):
        snapshot = repo.query(spec).to_dict()
        with infra_schema.connect(repo.db_path, read_only=True) as conn:
            conn.execute('BEGIN')
            info = repo._info(conn, spec.entity)
            table = ENTITY_TABLES[spec.entity]
            where, parameters = repo._where(spec.filters, set(info))
            if spec.entity == 'maintenance_history':
                where += (' AND ' if where else ' WHERE ') + "t.source_id IS NOT NULL AND t.status='performed'"
            order = ','.join('t.' + _quote(name) for name in repo._key(info) or list(info))
            full_rows = [dict(r) for r in conn.execute(f'SELECT t.* FROM {_quote(table)} t{where} ORDER BY {order}', parameters)]
            sources = repo._source_counts(conn, spec.entity, table, where, parameters)
            result_rows = _complete_query_rows(conn, spec, info, table, where, parameters)
        # Reuse and verify the repository's exact full-range digest contract,
        # including aggregate/group selection. Never treat capped rows as data.
        digest = content_hash({'entity': spec.entity, 'filters': spec.filters,
                               'group_by': spec.group_by, 'aggregates': spec.aggregates,
                               'rows': full_rows, 'source_counts': sources})
        if (digest != snapshot['content_hash'] or len(full_rows) != snapshot['total_count']
                or sources != snapshot['source_counts'] or result_rows[:spec.limit] != snapshot['rows']):
            raise ValueError('Inconsistent query snapshot')
        return _save_dataset(context, snapshot, full_rows, spec.to_dict(), _statistics(full_rows, info), target_hash, result_rows)


def _query_legacy(arguments, context):
    arguments = {**arguments, 'limit': int(arguments.get('limit', PREVIEW_LIMIT))}
    _check_context(context)
    entity = arguments['entity']
    if entity not in LEGACY_ENTITIES:
        raise ValueError('Unknown legacy entity')
    filters, limit = arguments.get('filters', {}), arguments.get('limit', PREVIEW_LIMIT)
    with infra_schema.connect(context.legacy_storage.db_path, read_only=True) as conn:
        conn.execute('BEGIN')
        info = {r['name']: dict(r) for r in conn.execute('PRAGMA table_info(' + _quote(entity) + ')')}
        if not info:
            raise ValueError('Legacy entity is unavailable')
        where, parameters = InfraRepository._where(filters, set(info))
        terms, names = [], []
        for term in arguments.get('order_by', []):
            name = term[1:] if term.startswith('-') else term
            if name not in info or name in names:
                raise ValueError('Invalid legacy order field')
            names.append(name)
            terms.append(_quote(name) + (' DESC' if term.startswith('-') else ' ASC'))
        if 'id' not in names:
            terms.append('id ASC')
        full_rows = [dict(r) for r in conn.execute(f'SELECT t.* FROM {_quote(entity)} t{where} ORDER BY id', parameters)]
        result_rows = [dict(r) for r in conn.execute(f'SELECT t.* FROM {_quote(entity)} t{where} ORDER BY ' + ','.join(terms), parameters)]
        rows = result_rows[:limit]
        target_hash = context.legacy_storage._decision_snapshot(conn)['target_hash']
    sources = {'legacy': len(full_rows)} if full_rows else {}
    snapshot = {'id': uuid4().hex, 'rows': rows, 'total_count': len(full_rows), 'returned_count': len(rows),
        'filters': filters, 'source_counts': sources, 'as_of': datetime.now(timezone.utc).isoformat(),
        'content_hash': content_hash({'entity': entity, 'filters': filters, 'rows': full_rows, 'source_counts': sources})}
    return _save_dataset(context, snapshot, full_rows, arguments, _statistics(full_rows, info), target_hash, result_rows)


def _register(context, kind, payload, target_hash):
    return context.sessions.register_record(context.session_id, context.run_id, kind, payload,
        target_hash=target_hash, tool_call_id=context.tool_call_id)


def _load(context, ident, kind):
    # Only trusted prepared prerequisites may use an explicit completed-run grant.
    # Computed bases retain their exact current-run ownership/target contract.
    if kind in ('forecast_model', 'cost_catalog'):
        return context.sessions.resolve_reference(context.session_id, context.run_id, ident, kind=kind)
    return context.sessions.load_record(context.session_id, context.run_id, ident, kind=kind)


def _list_maintenance_plans(arguments, context):
    _check_context(context)
    snapshot = context.legacy_storage.decision_snapshot()
    plans = generate_maintenance_plans(snapshot['inspections'], snapshot['settings']['monthly_budget'])
    lookup = {r['id']: r for r in snapshot['inspections']}
    output = []
    for plan in plans:
        linked = [lookup[ident] for ident in plan['linked_inspection_ids']]
        payload = {'plan': plan, 'inspections': linked, 'needs_migration': snapshot['needs_migration'], 'cutoff': snapshot['cutoff']}
        ident = _register(context, 'legacy_plan', payload, snapshot['target_hash'])
        output.append({'record_id': ident, **{k: v for k, v in plan.items() if k != 'linked_inspection_ids'},
                       'linked_inspection_count': len(linked)})
    return ToolResult(True, {'plans': output, 'needs_migration': snapshot['needs_migration'], 'cutoff': snapshot['cutoff']})


def _assess_condition(arguments, context):
    with _frozen_repository(context) as (repo, target_hash):
        result = assess_condition(repo, **arguments)
        ident = _register(context, 'assessment', result, target_hash)
    # PCI physical terms and full survey provenance remain in assistant storage.
    fields = {'status', 'value', 'raw_value', 'display_value', 'grade', 'dr_percent', 'iri_m_per_km'}
    metrics = {name: {k: v for k, v in metric.items() if k in fields} for name, metric in result.metrics.items()}
    return ToolResult(True, {'record_id': ident, 'assessment_id': result.id, 'status': result.status,
        'asset_id': result.asset_id, 'component_id': result.component_id, 'as_of': result.as_of,
        'metrics': metrics, 'source_counts': result.source_counts, 'input_count': len(result.input_ids),
        'input_hash': result.input_hash, 'standard_id': result.standard_id,
        'missing_inputs': result.missing_inputs[:PREVIEW_LIMIT], 'missing_input_count': len(result.missing_inputs),
        'limitations': result.limitations})


def _predict_condition(arguments, context):
    model = _load(context, arguments['model_id'], 'forecast_model')
    with _frozen_repository(context) as (repo, target_hash):
        result = predict_condition(repo, arguments['component_id'], origin_time=arguments['origin_time'],
            horizon_months=int(arguments['horizon_months']), model=model['payload'])
        ident = _register(context, 'forecast', result, target_hash)
    return ToolResult(True, {'record_id': ident, 'forecast_id': result.id, 'status': result.status,
        'asset_id': result.asset_id, 'component_id': result.component_id, 'metric': result.metric,
        'origin_time': result.origin_time, 'horizon_months': result.horizon_months,
        'values': result.values[:PREVIEW_LIMIT], 'input_hash': result.input_hash,
        'input_count': len(result.input_ids), 'source_counts': result.input_snapshot.get('source_counts', {}),
        'model_version': result.model_version, 'limitations': result.limitations})


def _propose_maintenance(arguments, context):
    _check_context(context)
    assessments = [_load(context, ident, 'assessment') for ident in arguments['assessment_ids']]
    forecasts = [_load(context, ident, 'forecast') for ident in arguments.get('forecast_ids', [])]
    catalog = _load(context, arguments['catalog_id'], 'cost_catalog')
    if not assessments or len({r['target_hash'] for r in assessments + forecasts}) != 1:
        raise ValueError('Proposal requires a single original business target')
    target_hash = assessments[0]['target_hash']
    candidates = propose_maintenance([AssessmentResult(**r['payload']) for r in assessments],
        forecasts=[ForecastResult(**r['payload']) for r in forecasts], budget=arguments['budget'], cost_catalog=catalog['payload'])
    output = []
    for candidate in candidates:
        linked_a = [r for r in assessments if r['payload']['id'] in candidate.assessment_ids]
        linked_f = [r for r in forecasts if r['payload']['id'] in candidate.forecast_ids]
        payload = {'candidate': candidate.to_dict(), 'assessments': [r['payload'] for r in linked_a],
                   'forecasts': [r['payload'] for r in linked_f], 'catalog_record_id': catalog['id'],
                   'assessment_record_ids': [r['id'] for r in linked_a], 'forecast_record_ids': [r['id'] for r in linked_f]}
        ident = _register(context, 'maintenance_candidate', payload, target_hash)
        output.append({'record_id': ident, 'candidate_id': candidate.id, 'asset_id': candidate.asset_id,
            'component_id': candidate.component_id, 'cost': candidate.cost, 'currency': candidate.currency,
            'budget': candidate.budget, 'budget_status': candidate.budget_status,
            'cost_basis': candidate.cost_basis, 'effect_basis': candidate.effect_basis,
            'action_count': len(candidate.actions), 'actions': candidate.actions[:PREVIEW_LIMIT],
            'assumptions': candidate.assumptions})
    return ToolResult(True, {'candidates': output})


def register_business_tools(registry, *, phase='core'):
    """Core domain execution belongs to leader; extended belongs to analysis."""
    if phase not in ('core', 'extended'):
        raise ValueError('Unknown tool phase')
    registry.register('describe_data', _object(description='Describe available whitelisted data fields.'), {'sql'}, _describe_data)
    registry.register('query_data', QUERY_SCHEMA, {'sql'}, _query_data)
    registry.register('query_legacy', LEGACY_QUERY_SCHEMA, {'sql'}, _query_legacy)
    if phase == 'extended': _register_extended_tools(registry)
    domain = {'leader'} if phase == 'core' else {'analysis'}
    registry.register('list_maintenance_plans', _object(), domain, _list_maintenance_plans)
    registry.register('assess_condition', _object({'component_id': _TEXT, 'as_of': _TEXT,
        'standard_id': {'type': 'string', 'enum': ['JTG 5210-2018']},
        'metrics': {'type': 'array', 'items': {'type': 'string', 'enum': ['RQI', 'PCI', 'PQI', 'MQI']}, 'minItems': 1, 'maxItems': 4}},
        ['component_id', 'as_of', 'standard_id', 'metrics']), domain, _assess_condition)
    registry.register('predict_condition', _object({'component_id': _TEXT, 'origin_time': _TEXT,
        'horizon_months': {'type': 'integer', 'const': 12}, 'model_id': _TEXT},
        ['component_id', 'origin_time', 'horizon_months', 'model_id']), domain, _predict_condition)
    registry.register('propose_maintenance', _object({'assessment_ids': {**_IDS, 'minItems': 1},
        'forecast_ids': _IDS, 'catalog_id': _TEXT, 'budget': {'type': 'number', 'minimum': 0}},
        ['assessment_ids', 'catalog_id', 'budget']), domain, _propose_maintenance)


def _search_knowledge(arguments, context):
    if context.knowledge is None:
        return ToolResult(False, error='knowledge_unavailable')
    # KnowledgeService.search holds this reentrant lock internally. Keep it
    # until query-specific diagnostics have been detached for concurrent sessions.
    with context.knowledge._lock:
        matches = context.knowledge.search(arguments['query'], filters=arguments['filters'],
                                           top_k=int(arguments.get('top_k',5)))
        payload = json.loads(json.dumps({'query':arguments['query'], 'filters':arguments['filters'],
            'matches':matches, 'diagnostics':context.knowledge.last_diagnostics}, allow_nan=False))
    matches = payload['matches']
    ident = _register(context, 'knowledge', payload, content_hash(payload))
    return ToolResult(True, {'knowledge_id':ident, 'matches':matches,
        'diagnostics':payload['diagnostics'], 'evidence_status':'bounded_source_candidates' if matches else 'no_evidence',
        'limitations':'Source candidates are not general entailment or final-answer certification.'})


def _render_chart(arguments, context):
    from dataclasses import asdict
    from services.mas.artifacts import ArtifactService
    artifact = ArtifactService().chart(arguments['dataset_id'], arguments['spec'], context)
    return ToolResult(True, {'artifact_id':artifact.id}, [asdict(artifact)])


def _write_report(arguments, context):
    from dataclasses import asdict
    from services.mas.artifacts import ArtifactService
    artifacts = ArtifactService().report(arguments['title'], arguments['sections'], arguments['source_ids'], context)
    return ToolResult(True, {'artifact_ids':[a.id for a in artifacts]}, [asdict(a) for a in artifacts])


def _register_extended_tools(registry):
    from services.mas.artifacts import CHART_SPEC, REPORT_SCHEMA
    knowledge_filters = _object({key:_TEXT for key in ('document_id','standard_id','code','edition','source_kind',
        'asset_type','component_type','jurisdiction')} | {'is_fixture':{'type':'boolean'}})
    registry.register('search_knowledge', _object({'query':{'type':'string','minLength':1,'maxLength':4000},
        'filters':knowledge_filters, 'top_k':{'type':'integer','minimum':1,'maximum':5}},['query','filters']),
        {'leader','sql','analysis','document'},_search_knowledge)
    registry.register('render_chart', _object({'dataset_id':_TEXT,'spec':CHART_SPEC},['dataset_id','spec']),
        {'visualization'},_render_chart)
    registry.register('write_report', REPORT_SCHEMA, {'document'}, _write_report)
