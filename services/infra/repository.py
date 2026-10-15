"""Whitelisted reads and atomic, optimistic, idempotent infrastructure imports.

Constructing a repository never opens or migrates a database. Formal analysis and
maintenance writes use explicit confirmed methods, separate from the import API.
"""
from datetime import datetime, timezone
from copy import deepcopy
import json
import math
from pathlib import Path
import re
from uuid import uuid4

from services.infra import schema
from services.infra.contracts import (
    DatasetSnapshot, ImportBatch, ImportReceipt, QuerySpec, canonical_json, content_hash,
)

MAX_QUERY_LIMIT = 10_000
IMPORT_ENTITIES = ('assets', 'components', 'evidence', 'inspections', 'observations', 'legacy_links', 'maintenance_history')
ENTITY_TABLES = {**schema.TABLES, 'maintenance_history': 'infra_maintenance'}
SOURCE_KINDS = frozenset(('ltpp', 'simulated', 'vehicle', 'legacy', 'manual'))
LEGACY_TABLES = ('settings', 'inspections', 'decisions', 'ai_analyses')
OPERATORS = {'eq': '=', 'ne': '<>', 'lt': '<', 'lte': '<=', 'gt': '>', 'gte': '>='}
AGGREGATES = frozenset(('count', 'sum', 'avg', 'min', 'max'))
_ALIAS = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')
_DATE_FIELDS = frozenset(('imported_at', 'observed_at', 'recorded_at', 'capture_time',
                          'as_of', 'origin_time', 'planned_at', 'performed_at', 'verified_at'))


def _quote(identifier):
    # Every caller validates user identifiers against table_info or a fixed list.
    return '"' + identifier.replace('"', '""') + '"'


def _scalar(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise ValueError('Filter values must be finite JSON scalars')


def _date(value, field):
    if value is None:
        return
    if not isinstance(value, str):
        raise ValueError(f'{field} must be an ISO datetime with timezone')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(f'{field} must be an ISO datetime with timezone') from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f'{field} must include a timezone')
    return parsed.astimezone(timezone.utc).isoformat()


class InfraRepository:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    def migrate(self):
        return schema.migrate(self.db_path)

    def assessment_inputs(self, component_id: str, *, as_of: str) -> dict:
        """Full evidence in one read transaction; no preview truncation or writes.

        This is a parameterized component read, not arbitrary SQL. Applicability,
        candidate inspection/observation rows and provenance are frozen together.
        Measurement time is the cutoff; import time is retained, never substituted.
        """
        if not isinstance(component_id, str) or not component_id.strip():
            raise ValueError('component_id is required')
        cutoff = _date(as_of, 'as_of')
        if cutoff is None:
            raise ValueError('as_of is required')
        with schema.connect(self.db_path, read_only=True) as conn:
            conn.execute('BEGIN')
            self._require_schema(conn)
            component = conn.execute('SELECT * FROM infra_components WHERE id=?', (component_id,)).fetchone()
            if component is None:
                raise ValueError('Unknown assessment component')
            asset = conn.execute('SELECT * FROM infra_assets WHERE id=?', (component['asset_id'],)).fetchone()
            inspections = [dict(row) for row in conn.execute(
                'SELECT * FROM infra_inspections WHERE component_id=? AND observed_at<=? ORDER BY id',
                (component_id, cutoff))]
            observations = [dict(row) for row in conn.execute(
                'SELECT o.* FROM infra_observations o JOIN infra_inspections i ON i.id=o.inspection_id '
                'WHERE i.component_id=? AND i.observed_at<=? ORDER BY o.id', (component_id, cutoff))]
            sources = [dict(row) for row in conn.execute(
                'SELECT s.* FROM infra_sources s WHERE s.id=? OR s.id IN '
                '(SELECT source_id FROM infra_inspections WHERE component_id=? AND observed_at<=?) ORDER BY s.id',
                (asset['source_id'], component_id, cutoff))]
            evidence = [dict(row) for row in conn.execute(
                'SELECT e.* FROM infra_evidence e WHERE e.id IN '
                '(SELECT o.evidence_id FROM infra_observations o JOIN infra_inspections i ON i.id=o.inspection_id '
                'WHERE i.component_id=? AND i.observed_at<=?) ORDER BY e.id', (component_id, cutoff))]
            result = {'component':dict(component), 'asset':dict(asset), 'as_of':cutoff,
                      'inspections':inspections, 'observations':observations,
                      'sources':sources, 'evidence':evidence}
            canonical_json(result)
            conn.commit()
            return result

    def prediction_inputs(self, *, metric: str, component_id: str | None = None,
                          as_of: str | None = None) -> dict:
        """Full prediction evidence in one parameterized read-only transaction.

        No preview limit, migration or writes. An optional observation-time
        cutoff also excludes later performed maintenance. Recorded/import times
        are provenance, not proof of historical real-time availability.
        """
        if not isinstance(metric, str) or not metric.strip():
            raise ValueError('metric is required')
        if component_id is not None and (not isinstance(component_id, str) or not component_id.strip()):
            raise ValueError('component_id is required')
        cutoff = _date(as_of, 'as_of') if as_of is not None else None
        with schema.connect(self.db_path, read_only=True) as conn:
            conn.execute('BEGIN')
            self._require_schema(conn)
            components = [dict(r) for r in conn.execute(
                'SELECT * FROM infra_components WHERE (? IS NULL OR id=?) ORDER BY id',
                (component_id, component_id))]
            if component_id is not None and not components:
                raise ValueError('Unknown prediction component')
            assets = [dict(r) for r in conn.execute(
                'SELECT a.* FROM infra_assets a WHERE EXISTS '
                '(SELECT 1 FROM infra_components c WHERE c.asset_id=a.id AND (? IS NULL OR c.id=?)) ORDER BY a.id',
                (component_id, component_id))]
            inspections = [dict(r) for r in conn.execute(
                'SELECT i.* FROM infra_inspections i WHERE i.component_id IS NOT NULL '
                'AND (? IS NULL OR i.component_id=?) AND (? IS NULL OR i.observed_at<=?) '
                'ORDER BY i.id', (component_id, component_id, cutoff, cutoff))]
            observations = [dict(r) for r in conn.execute(
                'SELECT o.* FROM infra_observations o JOIN infra_inspections i ON i.id=o.inspection_id '
                'WHERE o.metric_code=? AND i.component_id IS NOT NULL '
                'AND (? IS NULL OR i.component_id=?) AND (? IS NULL OR i.observed_at<=?) '
                'ORDER BY o.id', (metric, component_id, component_id, cutoff, cutoff))]
            maintenance = [dict(r) for r in conn.execute(
                "SELECT m.* FROM infra_maintenance m WHERE m.status='performed' AND m.performed_at IS NOT NULL "
                'AND EXISTS (SELECT 1 FROM infra_components c WHERE c.asset_id=m.asset_id '
                'AND (m.component_id IS NULL OR m.component_id=c.id) AND (? IS NULL OR c.id=?)) '
                'AND (? IS NULL OR m.performed_at<=?) ORDER BY m.id',
                (component_id, component_id, cutoff, cutoff))]
            source_ids = {r['source_id'] for r in assets + inspections + maintenance if r.get('source_id')}
            sources = [dict(r) for r in conn.execute('SELECT * FROM infra_sources ORDER BY id')
                       if r['id'] in source_ids]
            # Import trace contains the entire export, including future rows.
            # Keep source conventions/coverage but never carry that trace as
            # prediction-time inputs; linked records retain their own IDs.
            for source in sources:
                if source['units_description']:
                    try:
                        meta = json.loads(source['units_description'])
                    except (TypeError, ValueError):
                        meta = {}
                    if isinstance(meta, dict):
                        meta = {k:v for k,v in meta.items() if k not in ('records','history_records')}
                        source['units_description'] = canonical_json(meta)
            result = {'metric':metric, 'as_of':cutoff, 'components':components,
                      'assets':assets, 'inspections':inspections, 'observations':observations,
                      'maintenance':maintenance, 'sources':sources}
            canonical_json(result)
            conn.commit()
            return result

    @staticmethod
    def _require_schema(conn):
        if schema.current_version(conn) != schema.VERSION:
            raise ValueError('Infrastructure schema is not migrated; call migrate explicitly')

    @staticmethod
    def _info(conn, entity):
        if not isinstance(entity, str) or entity not in ENTITY_TABLES:
            raise ValueError(f'Unknown infrastructure entity: {entity!r}')
        return {r['name']: dict(r) for r in conn.execute(
            f'PRAGMA table_info({_quote(ENTITY_TABLES[entity])})')}

    @staticmethod
    def _key(info):
        return [name for name, item in sorted(info.items(), key=lambda pair: pair[1]['pk'])
                if item['pk']]

    @staticmethod
    def _where(filters, columns):
        if not isinstance(filters, dict):
            raise ValueError('filters must be an object')
        clauses, parameters = [], []
        for field, condition in filters.items():
            if not isinstance(field, str) or field not in columns:
                raise ValueError(f'Unknown filter field: {field!r}')
            expression = 't.' + _quote(field)
            operations = condition if isinstance(condition, dict) else {'eq': condition}
            if not operations:
                raise ValueError('Filter operator object cannot be empty')
            for operator, value in operations.items():
                if operator == 'is_null':
                    if not isinstance(value, bool):
                        raise ValueError('is_null requires a boolean')
                    clauses.append(expression + (' IS NULL' if value else ' IS NOT NULL'))
                elif operator == 'in':
                    if not isinstance(value, list):
                        raise ValueError('in requires a list')
                    if len(value) > MAX_QUERY_LIMIT:
                        raise ValueError('in list exceeds query bound')
                    values = [_scalar(_date(v, field) if field in _DATE_FIELDS else v) for v in value]
                    if not values:
                        clauses.append('0')
                    else:
                        clauses.append(expression + ' IN (' + ','.join('?' for _ in values) + ')')
                        parameters.extend(values)
                elif operator in OPERATORS:
                    value = _scalar(_date(value, field) if field in _DATE_FIELDS else value)
                    if value is None:
                        if operator not in ('eq', 'ne'):
                            raise ValueError('NULL comparisons require eq, ne or is_null')
                        clauses.append(expression + (' IS NULL' if operator == 'eq' else ' IS NOT NULL'))
                    else:
                        clauses.append(expression + ' ' + OPERATORS[operator] + ' ?')
                        parameters.append(value)
                else:
                    raise ValueError(f'Unknown filter operator: {operator!r}')
        return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), parameters

    @staticmethod
    def _names(value, allowed, label):
        if not isinstance(value, list) or any(not isinstance(item, str) or item not in allowed for item in value):
            raise ValueError(f'{label} must contain whitelisted field names')
        if len(set(value)) != len(value):
            raise ValueError(f'{label} cannot contain duplicates')
        return value

    @staticmethod
    def _source_counts(conn, entity, table, where, parameters):
        # Provenance is resolved once per matched row; association tables do not
        # multiply rows by all inputs. Observation provenance is its inspection.
        joins = {
            'components': ' LEFT JOIN infra_assets a ON a.id=t.asset_id LEFT JOIN infra_sources s ON s.id=a.source_id',
            'observations': ' LEFT JOIN infra_inspections i ON i.id=t.inspection_id LEFT JOIN infra_sources s ON s.id=i.source_id',
            'forecast_inputs': ' LEFT JOIN infra_observations o ON o.id=t.observation_id LEFT JOIN infra_inspections i ON i.id=o.inspection_id LEFT JOIN infra_sources s ON s.id=i.source_id',
            'assessment_inputs': ' LEFT JOIN infra_observations o ON o.id=t.observation_id LEFT JOIN infra_inspections i ON i.id=o.inspection_id LEFT JOIN infra_sources s ON s.id=i.source_id',
        }
        if entity == 'legacy_links':
            kind, join = "'legacy'", ''
        elif entity == 'sources':
            kind, join = 't.kind', ''
        elif entity in ('assets', 'inspections', 'evidence', 'maintenance', 'maintenance_history'):
            kind, join = 's.kind', ' LEFT JOIN infra_sources s ON s.id=t.source_id'
        elif entity in joins:
            kind, join = 's.kind', joins[entity]
        else:
            kind, join = 'NULL', ''
        sql = f'SELECT COALESCE({kind},\'unattributed\') AS kind, count(*) AS n FROM {_quote(table)} t{join}{where} GROUP BY kind ORDER BY kind'
        return {row['kind']: row['n'] for row in conn.execute(sql, parameters)}

    def query(self, spec: QuerySpec) -> DatasetSnapshot:
        if isinstance(spec, dict):
            allowed = frozenset(QuerySpec.__dataclass_fields__)
            if set(spec) - allowed or 'entity' not in spec:
                raise ValueError('Unknown or missing query parameters')
            spec = QuerySpec(**spec)
        if not isinstance(spec, QuerySpec):
            raise ValueError('query requires QuerySpec or an object')
        # Freeze nested caller-owned lists/dicts before using them for SQL,
        # provenance metadata or the content hash. Frozen dataclasses alone do
        # not detach their nested JSON values.
        try:
            spec = deepcopy(spec)
            canonical_json(spec)
        except (TypeError, ValueError) as exc:
            raise ValueError('Query parameters must be finite JSON') from exc
        if type(spec.limit) is not int or not 0 <= spec.limit <= MAX_QUERY_LIMIT:
            raise ValueError(f'limit must be an integer between 0 and {MAX_QUERY_LIMIT}')
        with schema.connect(self.db_path, read_only=True) as conn:
            conn.execute('BEGIN')
            self._require_schema(conn)
            info = self._info(conn, spec.entity)
            columns = set(info)
            table = ENTITY_TABLES[spec.entity]
            where, parameters = self._where(spec.filters, columns)
            if spec.entity == 'maintenance_history':
                where += (' AND ' if where else ' WHERE ') + "t.source_id IS NOT NULL AND t.status='performed'"
            groups = self._names(spec.group_by, columns, 'group_by')
            if not isinstance(spec.aggregates, dict):
                raise ValueError('aggregates must be an object')
            selections = ['t.' + _quote(name) for name in groups]
            aliases = []
            reserved_aliases = {name.casefold() for name in columns}
            for alias, aggregate in spec.aggregates.items():
                if not isinstance(alias, str) or not _ALIAS.fullmatch(alias) or alias.casefold() in reserved_aliases:
                    raise ValueError(f'Invalid or colliding aggregate alias: {alias!r}')
                if not isinstance(aggregate, dict) or set(aggregate) != {'function', 'field'}:
                    raise ValueError('Aggregate requires exactly function and field')
                function, field = aggregate['function'], aggregate['field']
                if not isinstance(function, str) or function not in AGGREGATES:
                    raise ValueError('Unknown aggregate function')
                if not isinstance(field, str) or (field not in columns and not (field == '*' and function == 'count')):
                    raise ValueError('Unknown aggregate field; only count supports *')
                if function in ('sum', 'avg') and info[field]['type'].upper() not in ('REAL', 'INTEGER'):
                    raise ValueError('sum and avg require declared numeric fields')
                argument = '*' if field == '*' else 't.' + _quote(field)
                selections.append(f'{function.upper()}({argument}) AS {_quote(alias)}')
                aliases.append(alias)
                reserved_aliases.add(alias.casefold())
            grouped = bool(groups or aliases)
            output_columns = set(groups + aliases) if grouped else columns
            if not isinstance(spec.order_by, list):
                raise ValueError('order_by must be a list')
            orders = []
            ordered_fields = []
            for term in spec.order_by:
                if not isinstance(term, str) or not term:
                    raise ValueError('order_by must contain field names')
                name = term[1:] if term.startswith('-') else term
                if name not in output_columns or name in ordered_fields:
                    raise ValueError(f'Unknown or duplicate order field: {name!r}')
                orders.append(_quote(name) + (' DESC' if term.startswith('-') else ' ASC'))
                ordered_fields.append(name)
            # Tie-breakers make preview selection deterministic even when callers
            # sort by a non-unique metric. Hash order is always primary-key order.
            default_keys = groups if grouped else self._key(info) or list(info)
            for name in default_keys:
                if name not in ordered_fields:
                    orders.append(_quote(name) + ' ASC')
            primary = self._key(info) or list(info)
            raw_order = ','.join('t.' + _quote(name) for name in primary)
            full_rows = [dict(row) for row in conn.execute(
                f'SELECT t.* FROM {_quote(table)} t{where} ORDER BY {raw_order}', parameters)]
            select = ','.join(selections) if grouped else 't.*'
            grouping = ' GROUP BY ' + ','.join('t.' + _quote(name) for name in groups) if groups else ''
            ordering = ' ORDER BY ' + ','.join(orders) if orders else ''
            rows = [dict(row) for row in conn.execute(
                f'SELECT {select} FROM {_quote(table)} t{where}{grouping}{ordering} LIMIT ?',
                [*parameters, spec.limit])]
            try:
                canonical_json(rows)
            except (TypeError, ValueError) as exc:
                raise ValueError('Query result must contain finite JSON values; aggregate may overflow') from exc
            source_counts = self._source_counts(conn, spec.entity, table, where, parameters)
            digest = content_hash({'entity': spec.entity, 'filters': spec.filters,
                                   'group_by': spec.group_by, 'aggregates': spec.aggregates,
                                   'rows': full_rows, 'source_counts': source_counts})
            conn.commit()
        return DatasetSnapshot(uuid4().hex, rows, len(full_rows), len(rows),
                               json.loads(canonical_json(spec.filters)), source_counts,
                               datetime.now(timezone.utc).isoformat(), digest)

    def _snapshot_hash(self, conn):
        self._require_schema(conn)
        names = [table for entity, table in schema.TABLES.items() if entity != 'operations']
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        names.extend(table for table in LEGACY_TABLES if table in existing)
        state = {}
        for table in sorted(names):
            rows = [dict(row) for row in conn.execute(f'SELECT * FROM {_quote(table)}')]
            rows.sort(key=canonical_json)
            state[table] = rows
        return content_hash(state)

    def snapshot_hash(self) -> str:
        """Hash all infrastructure business rows plus existing legacy business rows.

        Operations and schema metadata are excluded, so a skipped import or a
        receipt-only write does not invalidate a business-state confirmation.
        """
        with schema.connect(self.db_path, read_only=True) as conn:
            conn.execute('BEGIN')
            digest = self._snapshot_hash(conn)
            conn.commit()
            return digest

    @staticmethod
    def _record(conn, record, info):
        if not isinstance(record, dict) or set(record) - set(info):
            raise ValueError('Record contains unknown fields or is not an object')
        normalized = {}
        for name, column in info.items():
            if name in record:
                value = record[name]
            elif column['dflt_value'] is not None:
                value = conn.execute('SELECT ' + column['dflt_value']).fetchone()[0]
            else:
                value = None
            if value is not None:
                if name.endswith('_json'):
                    try:
                        value = canonical_json(json.loads(value) if isinstance(value, str) else value)
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f'{name} requires valid finite JSON') from exc
                else:
                    _scalar(value)
                    declared = column['type'].upper()
                    if declared == 'TEXT' and not isinstance(value, str):
                        raise ValueError(f'{name} requires text')
                    if declared == 'INTEGER' and type(value) is not int:
                        raise ValueError(f'{name} requires an integer')
                    if declared == 'REAL' and (type(value) not in (int, float) or not math.isfinite(value)):
                        raise ValueError(f'{name} requires a finite number')
                if name in _DATE_FIELDS:
                    value = _date(value, name)
            normalized[name] = value
        return normalized

    @staticmethod
    def _insert_or_skip(conn, table, record, info):
        keys = InfraRepository._key(info)
        predicate = ' AND '.join(_quote(name) + ' IS ?' for name in keys)
        existing = conn.execute(f'SELECT * FROM {_quote(table)} WHERE {predicate}',
                                [record[name] for name in keys]).fetchone()
        if existing is not None:
            if dict(existing) != record:
                raise ValueError(f'Record conflict in {table}: ' + canonical_json({k: record[k] for k in keys}))
            return False
        names = list(record)
        conn.execute(f'INSERT INTO {_quote(table)} (' + ','.join(_quote(name) for name in names)
                     + ') VALUES (' + ','.join('?' for _ in names) + ')', [record[name] for name in names])
        return True

    @staticmethod
    def _parents_first(records):
        # Parent references within one batch need not appear before their children.
        remaining, done, ordered = list(records), set(), []
        ids = {record.get('id') for record in records}
        while remaining:
            ready = [record for record in remaining
                     if record.get('parent_id') not in ids or record.get('parent_id') in done]
            if not ready:
                raise ValueError('Cyclic parent references in import')
            for record in ready:
                ordered.append(record)
                done.add(record.get('id'))
                remaining.remove(record)
        return ordered

    @staticmethod
    def _validate_history(record, source_kind):
        if source_kind == 'legacy':
            raise ValueError('Legacy decisions do not establish performed maintenance')
        source_key = record['source_record_id']
        if not isinstance(source_key, str) or not source_key.strip():
            raise ValueError('Historical maintenance requires a source record key')
        if record['status'] != 'performed' or not record['performed_at']:
            raise ValueError('Historical maintenance requires a performed event and date')
        expected_identity = f"historical:{record['source_id']}:{source_key}"
        if record['candidate_id'] != expected_identity:
            raise ValueError('Historical identity cannot refer to a formal maintenance proposal')
        currency = record['currency']
        if record['actual_cost'] is not None and (
                currency is None or currency.strip().casefold() in ('', 'unknown')):
            raise ValueError('Historical cost requires an explicit currency')
        if any(record[name] is not None for name in ('planned_at', 'estimated_cost', 'cost_catalog_version', 'proposal_json')):
            raise ValueError('Historical import cannot approve a future maintenance plan')

    @staticmethod
    def _analysis_results(assessments, forecasts):
        from services.infra.contracts import AssessmentResult, ForecastResult
        if not isinstance(assessments,list) or not isinstance(forecasts,list) or not (assessments or forecasts):
            raise ValueError('Nonempty analysis snapshot lists are required')
        def convert(values, contract):
            results=[]
            for value in values:
                try:
                    data=value.to_dict() if isinstance(value,contract) else value
                    results.append(contract(**json.loads(canonical_json(data))))
                except (TypeError,ValueError) as exc:
                    raise ValueError('Invalid or partial analysis snapshot') from exc
            if len({r.id for r in results})!=len(results):
                raise ValueError('Duplicate analysis snapshot IDs')
            return results
        return convert(assessments,AssessmentResult),convert(forecasts,ForecastResult)

    def _validate_analysis(self, assessments, forecasts):
        # Caller holds BEGIN IMMEDIATE before these reads. Separate read-only
        # connections see one committed state; no other writer can change it.
        # All validation finishes before the transaction's first business write.
        from services.infra.assessment import assess_condition
        from services.infra.prediction import predict_condition
        for result in assessments:
            try:
                expected=assess_condition(self,result.component_id,as_of=result.as_of,
                    standard_id=result.standard_id,metrics=result.input_snapshot['requested_metrics'])
            except (KeyError,TypeError,IndexError) as exc:
                raise ValueError('Partial assessment source snapshot') from exc
            if canonical_json(result)!=canonical_json(expected):
                raise ValueError('Assessment differs from its current source snapshot or algorithm')
        for result in forecasts:
            try:
                expected=predict_condition(self,result.component_id,origin_time=result.origin_time,
                    horizon_months=result.horizon_months,model=result.model_metadata)
            except (KeyError,TypeError,IndexError) as exc:
                raise ValueError('Partial forecast model or source snapshot') from exc
            if canonical_json(result)!=canonical_json(expected):
                raise ValueError('Forecast differs from its current source snapshot or model')

    def _persist_analysis(self, conn, assessments, forecasts):
        from services.infra.standards import get_standard
        for result in assessments:
            standard=get_standard(result.standard_id)
            standard_record={name:standard.get(name) for name in self._info(conn,'standards')}
            standard_record['applicability']=canonical_json(standard['applicability'])
            info=self._info(conn,'standards')
            self._insert_or_skip(conn,'infra_standards',self._record(conn,standard_record,info),info)
            info=self._info(conn,'assessments')
            row={'id':result.id,'asset_id':result.asset_id,'component_id':result.component_id,
                 'as_of':result.as_of,'standard_id':result.standard_id,'result_json':result.to_dict(),
                 'input_hash':result.input_hash,'algorithm_version':result.algorithm_version,'status':result.status}
            inserted=self._insert_or_skip(conn,'infra_assessments',self._record(conn,row,info),info)
            existing={r[0] for r in conn.execute('SELECT observation_id FROM infra_assessment_inputs WHERE assessment_id=?',(result.id,))}
            if not inserted and existing!=set(result.input_ids):
                raise ValueError('Saved assessment input associations are incomplete or mismatched')
            for ident in result.input_ids:
                conn.execute('INSERT OR IGNORE INTO infra_assessment_inputs VALUES(?,?)',(result.id,ident))
        for result in forecasts:
            info=self._info(conn,'forecasts')
            row={'id':result.id,'component_id':result.component_id,'metric_code':result.metric,
                 'origin_time':result.origin_time,'horizon_months':result.horizon_months,
                 'model_version':result.model_version,'input_hash':result.input_hash,
                 'values_json':result.values,'limitations_json':result.limitations,
                 'status':result.status,'result_json':result.to_dict()}
            inserted=self._insert_or_skip(conn,'infra_forecasts',self._record(conn,row,info),info)
            existing={r[0] for r in conn.execute('SELECT observation_id FROM infra_forecast_inputs WHERE forecast_id=?',(result.id,))}
            if not inserted and existing!=set(result.input_ids):
                raise ValueError('Saved forecast input associations are incomplete or mismatched')
            for ident in result.input_ids:
                conn.execute('INSERT OR IGNORE INTO infra_forecast_inputs VALUES(?,?)',(result.id,ident))

    @staticmethod
    def _confirmed_operation(conn, command, operation_id, payload_hash):
        if not isinstance(operation_id,str) or not operation_id.strip():
            raise ValueError('operation_id is required')
        old=conn.execute('SELECT * FROM infra_operations WHERE operation_id=?',(operation_id,)).fetchone()
        if old is None: return None
        if old['command']!=command or old['payload_hash']!=payload_hash:
            raise ValueError('operation_id conflict with different command or payload')
        if old['state']!='committed':
            raise ValueError('Operation requires review')
        return json.loads(old['receipt_json'])

    @staticmethod
    def _analysis_receipt(conn, command, operation_id, payload_hash, receipt):
        conn.execute('INSERT INTO infra_operations VALUES(?,?,?,?,?,?)',
                     (operation_id,command,payload_hash,'committed',canonical_json(receipt),schema.now_text()))
        conn.commit()
        return receipt

    def save_analysis(self, assessments, forecasts, *, operation_id: str, expected_hash: str) -> dict:
        """Trusted confirmed application boundary; pure calculations never call it."""
        assessments,forecasts=self._analysis_results(assessments,forecasts)
        payload_hash=content_hash({'assessments':[a.to_dict() for a in assessments],
            'forecasts':[f.to_dict() for f in forecasts],'expected_hash':expected_hash})
        with schema.connect(self.db_path) as conn:
            conn.execute('BEGIN IMMEDIATE'); self._require_schema(conn)
            receipt=self._confirmed_operation(conn,'save_analysis',operation_id,payload_hash)
            if receipt is not None: conn.commit(); return receipt
            if self._snapshot_hash(conn)!=expected_hash:
                raise ValueError('Stale target snapshot; prepare and confirm again')
            self._validate_analysis(assessments,forecasts)
            self._persist_analysis(conn,assessments,forecasts)
            receipt={'state':'committed','operation_id':operation_id,
                'assessment_ids':[a.id for a in assessments],'forecast_ids':[f.id for f in forecasts]}
            return self._analysis_receipt(conn,'save_analysis',operation_id,payload_hash,receipt)

    def approve_maintenance(self, candidate, assessments, forecasts, *, operation_id: str, expected_hash: str) -> dict:
        from services.infra.contracts import MaintenanceCandidate
        from services.infra.maintenance import propose_maintenance
        assessments,forecasts=self._analysis_results(assessments,forecasts)
        try:
            candidate=MaintenanceCandidate(**json.loads(canonical_json(candidate.to_dict() if isinstance(candidate,MaintenanceCandidate) else candidate)))
        except (TypeError,ValueError) as exc: raise ValueError('Invalid maintenance candidate snapshot') from exc
        payload_hash=content_hash({'candidate':candidate.to_dict(),'assessments':[a.to_dict() for a in assessments],
            'forecasts':[f.to_dict() for f in forecasts],'expected_hash':expected_hash})
        with schema.connect(self.db_path) as conn:
            conn.execute('BEGIN IMMEDIATE'); self._require_schema(conn)
            receipt=self._confirmed_operation(conn,'approve_maintenance',operation_id,payload_hash)
            if receipt is not None: conn.commit(); return receipt
            if self._snapshot_hash(conn)!=expected_hash:
                raise ValueError('Stale target snapshot; prepare and confirm again')
            if set(candidate.assessment_ids)!={a.id for a in assessments} or set(candidate.forecast_ids)!={f.id for f in forecasts}:
                raise ValueError('Candidate bases are missing, partial or mismatched')
            if any((a.asset_id,a.component_id)!=(candidate.asset_id,candidate.component_id) for a in assessments) or any((f.asset_id,f.component_id)!=(candidate.asset_id,candidate.component_id) for f in forecasts):
                raise ValueError('Candidate and analysis ownership mismatch')
            self._validate_analysis(assessments,forecasts)
            proposals=propose_maintenance(assessments,forecasts=forecasts,budget=candidate.budget,cost_catalog=candidate.cost_catalog)
            if len(proposals)!=1 or canonical_json(proposals[0])!=canonical_json(candidate):
                raise ValueError('Candidate differs from its physical basis, quote catalog or budget')
            if candidate.budget_status!='sufficient' or candidate.cost is None:
                raise ValueError('Insufficient budget or awaiting quote; proposal cannot be approved')
            # Separate operation IDs cannot approve the same candidate twice.
            if conn.execute("SELECT 1 FROM infra_maintenance WHERE candidate_id=? AND status='approved'",(candidate.id,)).fetchone():
                raise ValueError('Maintenance candidate is already approved')
            self._persist_analysis(conn,assessments,forecasts)
            ids=[]; planned_at=schema.now_text(); info=self._info(conn,'maintenance')
            for index,action in enumerate(candidate.actions):
                ident=candidate.id+':action:'+str(index)
                row={'id':ident,'candidate_id':candidate.id,'asset_id':candidate.asset_id,'component_id':candidate.component_id,
                    'action':action['action'],'quantity':action['quantity'],'quantity_unit':action['quantity_unit'],
                    'unit_price':action['unit_price'],'cost_basis':action['cost_basis'],'effect_basis':candidate.effect_basis,
                    'cost_catalog_version':candidate.cost_catalog_version,'input_hash':candidate.input_hash,
                    'assumptions_json':candidate.assumptions,'planned_at':planned_at,'estimated_cost':action['estimated_cost'],
                    'currency':candidate.currency,'status':'approved','proposal_json':candidate.to_dict()}
                self._insert_or_skip(conn,'infra_maintenance',self._record(conn,row,info),info); ids.append(ident)
                for a in assessments: conn.execute('INSERT INTO infra_maintenance_assessments VALUES(?,?)',(ident,a.id))
                for f in forecasts: conn.execute('INSERT INTO infra_maintenance_forecasts VALUES(?,?)',(ident,f.id))
            receipt={'state':'committed','operation_id':operation_id,'candidate_id':candidate.id,
                'maintenance_ids':ids,'assessment_ids':[a.id for a in assessments],'forecast_ids':[f.id for f in forecasts]}
            return self._analysis_receipt(conn,'approve_maintenance',operation_id,payload_hash,receipt)

    def apply_import(self, batch: ImportBatch, *, operation_id: str, expected_hash: str, confirmation_hash: str | None = None) -> ImportReceipt:
        if not isinstance(batch, ImportBatch):
            raise ValueError('apply_import requires ImportBatch')
        if not isinstance(batch.content_hash, str) or not isinstance(batch.target_snapshot_hash, str):
            raise ValueError('Import hash metadata must be text')
        # Frozen dataclasses still contain mutable dicts. Hash and apply the same
        # detached JSON snapshot, even if a caller later mutates its preview.
        try:
            payload = json.loads(canonical_json(batch.payload()))
        except (TypeError, ValueError) as exc:
            raise ValueError('Import payload must be finite JSON') from exc
        batch = ImportBatch(**payload, id=batch.id, content_hash=batch.content_hash,
                            target_snapshot_hash=batch.target_snapshot_hash)
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError('operation_id is required')
        if not isinstance(expected_hash, str) or not expected_hash:
            raise ValueError('expected_hash is required')
        if not isinstance(batch.errors, list) or batch.errors:
            raise ValueError('Import batch has preparation errors; no rows may be applied')
        if not isinstance(batch.entities, dict) or set(batch.entities) - set(IMPORT_ENTITIES):
            raise ValueError('Import entity is not allowed')
        if not isinstance(batch.source, dict):
            raise ValueError('source must be an object')
        source_id = batch.source.get('id')
        kind = batch.source.get('kind')
        if not isinstance(source_id, str) or not source_id.strip() or not isinstance(kind, str) or kind not in SOURCE_KINDS:
            raise ValueError('source id and supported kind are required')
        actual_content_hash = batch.computed_hash()
        if confirmation_hash is not None and (not isinstance(confirmation_hash,str) or len(confirmation_hash)!=64 or any(c not in '0123456789abcdef' for c in confirmation_hash)):
            raise ValueError('confirmation_hash must be SHA256')
        payload_hash = actual_content_hash if confirmation_hash is None else content_hash({'content_hash':actual_content_hash,'confirmation_hash':confirmation_hash})
        if batch.content_hash and batch.content_hash != actual_content_hash:
            raise ValueError('Import content_hash mismatch')
        if batch.target_snapshot_hash and batch.target_snapshot_hash != expected_hash:
            raise ValueError('Import target_snapshot_hash mismatch')
        with schema.connect(self.db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._require_schema(conn)
            existing = conn.execute('SELECT * FROM infra_operations WHERE operation_id=?', (operation_id,)).fetchone()
            if existing is not None:
                if existing['command'] != 'import_batch' or existing['payload_hash'] != payload_hash:
                    raise ValueError('operation_id conflict with different command or payload')
                if existing['state'] != 'committed':
                    raise ValueError('operation_id is not committed; review required')
                receipt = ImportReceipt(**json.loads(existing['receipt_json']))
                conn.commit()
                return receipt
            if self._snapshot_hash(conn) != expected_hash:
                raise ValueError('Stale target snapshot; prepare and confirm again')
            source_info = self._info(conn, 'sources')
            old_source = conn.execute('SELECT * FROM infra_sources WHERE id=?', (source_id,)).fetchone()
            source_record = dict(batch.source)
            if 'imported_at' not in source_record:
                source_record['imported_at'] = old_source['imported_at'] if old_source else schema.now_text()
            source = self._record(conn, source_record, source_info)
            if old_source:
                for name in source_record:
                    if source[name] != old_source[name]:
                        raise ValueError(f'Source metadata conflict: {name}')
            else:
                self._insert_or_skip(conn, 'infra_sources', source, source_info)
            inserted = skipped = 0
            for entity in IMPORT_ENTITIES:
                records = batch.entities.get(entity, [])
                if not isinstance(records, list):
                    raise ValueError('Entity records must be a list')
                info = self._info(conn, entity)
                normalized = []
                for record in records:
                    if not isinstance(record, dict):
                        raise ValueError('Entity record must be an object')
                    record = dict(record)
                    if 'source_id' in info:
                        if 'source_id' in record and record['source_id'] != source_id:
                            raise ValueError('Record source_id conflicts with batch source')
                        record['source_id'] = source_id
                    normalized.append(self._record(conn, record, info))
                if entity in ('assets', 'components'):
                    normalized = self._parents_first(normalized)
                for record in normalized:
                    if entity == 'maintenance_history':
                        self._validate_history(record, batch.source['kind'])
                    if entity == 'observations':
                        owner = conn.execute('SELECT source_id FROM infra_inspections WHERE id=?',
                                             (record['inspection_id'],)).fetchone()
                        # Missing references are left to SQLite's foreign key check.
                        if owner is not None and owner['source_id'] != source_id:
                            raise ValueError('Observation inspection source conflicts with batch source')
                        if owner is not None and record['evidence_id'] is not None:
                            evidence = conn.execute('SELECT source_id FROM infra_evidence WHERE id=?',
                                                    (record['evidence_id'],)).fetchone()
                            if evidence is not None and evidence['source_id'] != owner['source_id']:
                                raise ValueError('Observation evidence source conflicts with inspection source')
                    if self._insert_or_skip(conn, ENTITY_TABLES[entity], record, info):
                        inserted += 1
                    else:
                        skipped += 1
            receipt = ImportReceipt(source_id, inserted, 0, skipped, 0, [], operation_id)
            conn.execute('INSERT INTO infra_operations (operation_id,command,payload_hash,state,receipt_json,created_at) VALUES(?,?,?,?,?,?)',
                         (operation_id, 'import_batch', payload_hash, 'committed',
                          canonical_json(receipt), schema.now_text()))
            conn.commit()
            return receipt
