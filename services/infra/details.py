"""Atomic, scoped presentation reads. No migrations, writes or model execution.

This is a new history snapshot taken when details are requested, not a claim
that histories existed at the earlier asset-query snapshot's instant. The hash
covers the complete scoped presentation data, independently of preview limits.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json

from services.infra import schema
from services.infra.contracts import canonical_json, content_hash


def _project(row, fields):
    return {key: row.get(key) for key in fields.split()}


def _json(value, kind):
    try:
        result = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return kind()
    return result if isinstance(result, kind) else kind()


def _strings(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _assumptions(value):
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return ['已保存假设格式无法读取']
    if data is None:
        return []
    if isinstance(data, list):
        rows = _strings(data)
        return rows + (['另有未展开的结构化假设'] if len(rows) != len(data) else [])
    if isinstance(data, dict):
        allowed = {'kind', 'effect', 'source', 'basis', 'limitation', 'simulated', 'coverage', 'note',
                   'date_precision', 'maintenance_coverage', 'cost'}
        rows = [key + ': ' + ('未提供' if val is None else str(val)) for key, val in data.items()
                if key in allowed and (val is None or isinstance(val, (str, int, float, bool)))]
        if len(rows) != len(data):
            rows.append('另有未展开的结构化或非展示假设字段')
        return rows
    return ['已保存假设格式不支持展开']


def _metrics(value):
    # Results may contain a complete evidence/export snapshot. Only named
    # display metric fields enter this read model; input snapshots never do.
    fields = ('status value display_value raw_value bounded_value grade unit method '
              'iri_m_per_km dr_percent surveyed_area_m2 weighted_damage_area_m2 '
              'available_weighted_area_m2 a0 a1').split()
    return {name: {key: metric[key] for key in fields if key in metric
                   and (metric[key] is None or isinstance(metric[key], (str, int, float, bool)))}
            for name, metric in value.items() if isinstance(metric, dict)}


def load_asset_details(db_path, asset_id, component_id=None, *, limit=100):
    """Return one asset's complete counts plus bounded history row previews.

    A component scope is exact: asset-wide records are visible in whole-asset
    scope only. All joins remain constrained by ownership; no caller SQL, paths,
    import traces, raw result/proposal JSON or unassociated legacy rows escape.
    """
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise ValueError('asset_id is required')
    if component_id is not None and (not isinstance(component_id, str) or not component_id.strip()):
        raise ValueError('component_id must be a nonempty ID or None')
    if type(limit) is not int or not 1 <= limit <= 10000:
        raise ValueError('limit must be between 1 and 10000')
    with schema.connect(db_path, read_only=True) as conn:
        conn.execute('BEGIN')
        if schema.current_version(conn) != schema.VERSION:
            raise ValueError('Infrastructure schema is not prepared; no automatic migration')
        asset = conn.execute('SELECT * FROM infra_assets WHERE id=?', (asset_id,)).fetchone()
        if asset is None:
            raise ValueError('Unknown asset')
        components = [dict(r) for r in conn.execute(
            'SELECT * FROM infra_components WHERE asset_id=? ORDER BY name,id', (asset_id,))]
        if component_id is not None and component_id not in {r['id'] for r in components}:
            raise ValueError('Component does not belong to selected asset')
        scope = (asset_id, component_id, component_id)
        inspections = [dict(r) for r in conn.execute(
            'SELECT * FROM infra_inspections WHERE asset_id=? AND (? IS NULL OR component_id=?) '
            'ORDER BY observed_at DESC,id', scope)]
        observations = [dict(r) for r in conn.execute(
            'SELECT o.* FROM infra_observations o JOIN infra_inspections i ON i.id=o.inspection_id '
            'WHERE i.asset_id=? AND (? IS NULL OR i.component_id=?) ORDER BY o.id', scope)]
        assessments = [dict(r) for r in conn.execute(
            'SELECT * FROM infra_assessments WHERE asset_id=? AND (? IS NULL OR component_id=?) '
            'ORDER BY as_of DESC,id', scope)]
        forecasts = [dict(r) for r in conn.execute(
            'SELECT f.* FROM infra_forecasts f JOIN infra_components c ON c.id=f.component_id '
            'WHERE c.asset_id=? AND (? IS NULL OR c.id=?) ORDER BY f.origin_time DESC,f.id', scope)]
        maintenance = [dict(r) for r in conn.execute(
            'SELECT * FROM infra_maintenance WHERE asset_id=? AND (? IS NULL OR component_id=?) '
            'ORDER BY COALESCE(performed_at,planned_at,\'\') DESC,id', scope)]
        # Association ownership is also checked at read time, not inferred from
        # JSON payload IDs. Static joins avoid preview-derived IN-list limits.
        assessment_inputs = [dict(r) for r in conn.execute(
            'SELECT x.* FROM infra_assessment_inputs x '
            'JOIN infra_assessments a ON a.id=x.assessment_id '
            'JOIN infra_observations o ON o.id=x.observation_id '
            'JOIN infra_inspections i ON i.id=o.inspection_id '
            'WHERE a.asset_id=? AND (? IS NULL OR a.component_id=?) AND i.asset_id=a.asset_id '
            'AND (a.component_id IS NULL OR i.component_id=a.component_id) ORDER BY x.assessment_id,x.observation_id', scope)]
        forecast_inputs = [dict(r) for r in conn.execute(
            'SELECT x.* FROM infra_forecast_inputs x JOIN infra_forecasts f ON f.id=x.forecast_id '
            'JOIN infra_components c ON c.id=f.component_id '
            'JOIN infra_observations o ON o.id=x.observation_id JOIN infra_inspections i ON i.id=o.inspection_id '
            'WHERE c.asset_id=? AND (? IS NULL OR c.id=?) AND i.asset_id=c.asset_id '
            'AND i.component_id=f.component_id ORDER BY x.forecast_id,x.observation_id', scope)]
        maintenance_assessments = [dict(r) for r in conn.execute(
            'SELECT x.* FROM infra_maintenance_assessments x JOIN infra_maintenance m ON m.id=x.maintenance_id '
            'JOIN infra_assessments a ON a.id=x.assessment_id WHERE m.asset_id=? '
            'AND (? IS NULL OR m.component_id=?) AND a.asset_id=m.asset_id '
            'AND (m.component_id IS NULL OR a.component_id=m.component_id) ORDER BY x.maintenance_id,x.assessment_id', scope)]
        maintenance_forecasts = [dict(r) for r in conn.execute(
            'SELECT x.* FROM infra_maintenance_forecasts x JOIN infra_maintenance m ON m.id=x.maintenance_id '
            'JOIN infra_forecasts f ON f.id=x.forecast_id JOIN infra_components c ON c.id=f.component_id '
            'WHERE m.asset_id=? AND (? IS NULL OR m.component_id=?) AND c.asset_id=m.asset_id '
            'AND (m.component_id IS NULL OR f.component_id=m.component_id) ORDER BY x.maintenance_id,x.forecast_id', scope)]
        source_ids = {dict(asset)['source_id']} | {r['source_id'] for r in inspections + maintenance if r.get('source_id')}
        sources = {}; source_dates = defaultdict(set)
        history_keys = {(r['source_id'], r['source_record_id']) for r in maintenance if r['source_id']}
        for source in conn.execute('SELECT id,kind,dataset_version,imported_at,sha256,units_description FROM infra_sources ORDER BY id'):
            if source['id'] not in source_ids:
                continue
            sources[source['id']] = _project(dict(source), 'id kind dataset_version imported_at sha256')
            # Import traces span the entire export. Resolve just the exact
            # selected historical event's original date, never return the trace.
            records = _json(source['units_description'], dict).get('history_records', [])
            if isinstance(records, list):
                for record in records:
                    if not isinstance(record, dict) or not isinstance(record.get('source_record_id'), str):
                        continue
                    key = (source['id'], record['source_record_id'])
                    original = record.get('original_performed_at')
                    if key in history_keys and isinstance(original, str) and original.strip():
                        source_dates[key].add(original)
        conn.commit()

    observation_rows = defaultdict(list)
    observation_sources = {}
    inspection_lookup = {r['id']: r for r in inspections}
    for row in observations:
        observation_rows[row['inspection_id']].append(_project(row,
            'id metric_code raw_value raw_unit value unit raw_label standard_label severity_class '
            'quality_flag missing_reason calibration_ref evidence_id'))
        observation_sources[row['id']] = sources.get(inspection_lookup[row['inspection_id']]['source_id'], {}).get('kind')

    def associations(rows, parent, child):
        result = defaultdict(list)
        for row in rows: result[row[parent]].append(row[child])
        return result

    ai = associations(assessment_inputs, 'assessment_id', 'observation_id')
    fi = associations(forecast_inputs, 'forecast_id', 'observation_id')
    ma = associations(maintenance_assessments, 'maintenance_id', 'assessment_id')
    mf = associations(maintenance_forecasts, 'maintenance_id', 'forecast_id')
    basis_kinds = {ident: sorted({observation_sources[o] for o in ids if observation_sources.get(o)})
                   for group in (ai, fi) for ident, ids in group.items()}
    histories = {'inspections': [], 'assessments': [], 'forecasts': [], 'maintenance': []}
    for row in inspections:
        item = _project(row, 'id asset_id component_id observed_at recorded_at method method_version '
                        'survey_batch_id direction lane chainage_start_m chainage_end_m surveyed_length_m surveyed_area_m2 source_record_id')
        item.update(source=sources.get(row['source_id'], {}), observations=observation_rows[row['id']])
        item['source_kinds'] = [item['source']['kind']] if item['source'] else []
        histories['inspections'].append(item)
    for row in assessments:
        data = _json(row['result_json'], dict)
        item = _project(row, 'id asset_id component_id as_of standard_id input_hash algorithm_version status')
        item.update(metrics=_metrics(data.get('metrics', {})) if isinstance(data.get('metrics'), dict) else {},
                    missing_inputs=_strings(data.get('missing_inputs')), limitations=_strings(data.get('limitations')),
                    observation_ids=ai[row['id']], source_kinds=basis_kinds.get(row['id'], []),
                    clauses=[_project(c, 'clause printed_page pdf_page purpose') for c in data.get('clauses', []) if isinstance(c, dict)]
                    if isinstance(data.get('clauses'), list) else [])
        histories['assessments'].append(item)
    for row in forecasts:
        item = _project(row, 'id component_id metric_code origin_time horizon_months model_version input_hash status')
        item.update(values=[_project(v, 'predicted_at value unit') for v in _json(row['values_json'], list) if isinstance(v, dict)],
                    limitations=_strings(_json(row['limitations_json'], list)), observation_ids=fi[row['id']],
                    source_kinds=basis_kinds.get(row['id'], []))
        histories['forecasts'].append(item)
    for row in maintenance:
        item = _project(row, 'id candidate_id asset_id component_id action quantity quantity_unit unit_price '
                        'cost_basis effect_basis cost_catalog_version input_hash planned_at performed_at '
                        'estimated_cost actual_cost currency status source_record_id')
        source = sources.get(row['source_id'], {})
        metadata = _json(row['assumptions_json'], dict)
        precision = metadata.get('date_precision')
        dates = source_dates.get((row['source_id'], row['source_record_id']), set())
        kinds = {source['kind']} if source else {kind for ident in ma[row['id']] + mf[row['id']] for kind in basis_kinds.get(ident, [])}
        item.update(source=source, source_kinds=sorted(kinds), assessment_ids=ma[row['id']], forecast_ids=mf[row['id']],
                    assumptions=_assumptions(row['assumptions_json']),
                    date_precision=precision if precision in ('day', 'second', 'instant') else None,
                    source_performed_at=next(iter(dates)) if len(dates) == 1 else None,
                    maintenance_coverage=metadata.get('maintenance_coverage') if isinstance(metadata.get('maintenance_coverage'), str) else None,
                    cost_status=metadata.get('cost') if isinstance(metadata.get('cost'), str) else None)
        histories['maintenance'].append(item)
    result = {'asset': _project(dict(asset), 'id name asset_type parent_id external_id crs source_id'),
              'components': [_project(r, 'id asset_id parent_id component_type name road_class pavement_type') for r in components],
              'source': sources.get(asset['source_id'], {}), 'selected_component_id': component_id or '',
              'scope_note': 'exact_component' if component_id else 'whole_asset', 'histories': histories}
    # Include all projected rows in the digest before applying display limits.
    digest = content_hash(result)
    result['histories'] = {name: {'rows': rows[:limit], 'total_count': len(rows), 'returned_count': min(limit, len(rows)),
        'source_counts': dict(sorted(Counter((r['source_kinds'][0] if len(r['source_kinds']) == 1 else
                                            'mixed' if r['source_kinds'] else 'unattributed') for r in rows).items()))}
        for name, rows in histories.items()}
    result.update(content_hash=digest, as_of=datetime.now(timezone.utc).isoformat())
    canonical_json(result)
    return result
