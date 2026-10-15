"""Deterministic, offline infrastructure previews. No database writes or downloads.

``prepare_ltpp`` reads explicitly mapped CSV/JSONL exports, not original Access
release packages. Synthetic exports must identify themselves as simulated.
"""
import csv
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import random
import re
import sqlite3

from services.infra.contracts import ImportBatch, canonical_json, content_hash

_ADAPTER_VERSION = 'offline-export-v1'
_CONVERSION_BASIS = 'International inch = 0.0254 m; international mile = 1609.344 m (exact).'


def _id(source, entity, key):
    return f'{entity}:' + content_hash([source, entity, key])[:32]


def _batch(source, entities, errors=None):
    preview = ImportBatch(source=source, entities=entities, errors=errors or [])
    digest = preview.computed_hash()
    return replace(preview, id='import:' + digest, content_hash=digest)


def _required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be nonempty text')
    return value


def _date_config(config, label='date'):
    if not isinstance(config, dict) or config.get('precision') not in ('day', 'second', 'instant'):
        raise ValueError(f'{label}.precision must be day, second or instant')
    if config['precision'] != 'instant':
        offset = config.get('timezone')
        if not isinstance(offset, str) or not re.fullmatch(r'[+-](?:0\d|1\d|2[0-3]):[0-5]\d', offset):
            raise ValueError(f'{label}.timezone requires an explicit ISO UTC offset')
        convention = 'start_of_day' if config['precision'] == 'day' else 'as_recorded'
        if config.get('convention') != convention:
            raise ValueError(f'{label}.convention must be {convention}')
    if 'format' in config:
        _required_text(config['format'], f'{label}.format')
    return config


def _date(value, config, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} date is required')
    try:
        parsed = (datetime.strptime(value, config['format']) if 'format' in config
                  else datetime.fromisoformat(value.replace('Z', '+00:00')))
        if config['precision'] == 'day':
            # A day convention may only anchor a date, never discard measured time.
            if parsed.time().replace(tzinfo=None).isoformat() != '00:00:00':
                raise ValueError('day precision cannot discard nonmidnight time')
            if 'format' not in config and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError('day date requires YYYY-MM-DD or an explicit format')
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            if config['precision'] == 'instant':
                raise ValueError('instant date requires a timezone')
            parsed = parsed.replace(tzinfo=datetime.fromisoformat(
                '2000-01-01T00:00:00' + config['timezone']).tzinfo)
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f'{label} date is invalid: {value!r}; {exc}') from exc


def _read(path):
    path = Path(path)
    if path.suffix.lower() not in ('.csv', '.jsonl'):
        raise ValueError('Export Access MDB/ACCDB tables from the original ZIP to UTF-8 CSV '
                         '(header + records) or JSONL (one object per line), preserving '
                         'source primary keys, dates, nulls and units; Access/ZIP input is unsupported')
    data = path.read_bytes()
    text = data.decode('utf-8-sig')
    rows, errors = [], []
    if path.suffix.lower() == '.csv':
        # csv.reader exposes blank records separately, so the position captured
        # before each record is its real starting physical line, even when a
        # quoted field spans several lines. DictReader skips blank lines inside
        # next(), hiding that start position.
        reader = csv.reader(io.StringIO(text, newline=''))
        names = next(reader, None)
        if not names or len(set(names)) != len(names) or any(not n for n in names):
            raise ValueError('CSV requires unique, nonempty header fields')
        while True:
            line = reader.line_num + 1
            try:
                values = next(reader)
            except StopIteration:
                break
            if not values:
                continue
            row = {name: values[n] if n < len(values) else None
                   for n, name in enumerate(names)}
            if len(values) != len(names):
                errors.append({'file': path.name, 'line': line,
                               'raw_row': {'columns': row,
                                           'extra_values': values[len(names):]},
                               'reason': 'CSV row does not match the header fields'})
            else:
                rows.append((line, row))
    else:
        for line, raw in enumerate(text.splitlines(), 1):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw, parse_constant=lambda v: (_ for _ in ()).throw(
                    ValueError(f'Nonfinite JSON value: {v}')))
                if not isinstance(row, dict):
                    raise ValueError('JSONL record must be an object')
                canonical_json(row)
            except (ValueError, TypeError) as exc:
                errors.append({'file': path.name, 'line': line, 'raw_row': raw, 'reason': str(exc)})
            else:
                rows.append((line, row))
    return data, rows, errors


def _primary_key(config):
    keys = config.get('primary_key')
    if not isinstance(keys, list) or not keys or len(set(keys)) != len(keys) or any(
            not isinstance(k, str) or not k for k in keys):
        raise ValueError('primary_key must be a nonempty list of distinct source field names')
    return keys


def _key(row, fields):
    values = []
    for field in fields:
        value = row.get(field)
        if value is None or value == '' or isinstance(value, (dict, list, bool)):
            raise ValueError(f'primary_key field {field!r} is missing or invalid')
        values.append(value)
    return canonical_json(values)


def _field(row, fields, name, required=False):
    field = fields.get(name)
    if field is None and not required:
        return None
    value = row.get(field)
    if required and (field is None or value is None or value == ''):
        raise ValueError(f'{name}{" date" if name in ("observed_at","recorded_at","performed_at") else ""} source field {field!r} is required')
    if isinstance(value, (dict, list, bool)):
        raise ValueError(f'{name} requires a scalar source value')
    return value


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f'{name} requires a finite nonnegative number')
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f'{name} requires a finite nonnegative number') from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError(f'{name} requires a finite nonnegative number')
    return result


def _normalize(raw, unit, metric, nulls):
    if raw is None or raw in nulls:
        return None, 'missing', 'missing', 'Source measurement is missing', None
    try:
        value = _number(raw, metric['code'])
    except ValueError as exc:
        return None, 'invalid', 'incompatible', str(exc), None
    if metric['code'] == 'iri' and unit == 'in/mile':
        return value * (25.4 / 1609.344), 'valid', 'converted', None, 'value_m_per_km = raw_value * 25.4 / 1609.344'
    if unit == metric['target_unit'] and isinstance(unit, str) and unit:
        return value, 'valid', 'direct', None, None
    return None, 'invalid', 'incompatible', f'Unknown or incompatible unit: {unit!r}', None


def _put(records, record, label):
    key = record['id']
    if key in records and records[key] != record:
        raise ValueError(f'Conflicting {label} definition: {key}')
    records[key] = record


def _mapping(mapping):
    if not isinstance(mapping, dict) or mapping.get('mapping_version') != 1:
        raise ValueError('mapping_version must be 1')
    source = mapping.get('source')
    if not isinstance(source, dict):
        raise ValueError('source provenance must be an object')
    for field in ('id', 'kind', 'dataset_version', 'uri'):
        _required_text(source.get(field), 'source.' + field)
    if source['kind'] not in ('ltpp', 'simulated'):
        raise ValueError('source.kind must be ltpp or simulated for this export adapter')
    has_recorded_field = isinstance(mapping.get('fields'), dict) and 'recorded_at' in mapping['fields']
    if not has_recorded_field or 'downloaded_at' in source:
        _required_text(source.get('downloaded_at'), 'source.downloaded_at')
        _date(source['downloaded_at'], {'precision': 'instant'}, 'source.downloaded_at')
    _primary_key(mapping)
    fields = mapping.get('fields')
    if not isinstance(fields, dict):
        raise ValueError('fields must be an object')
    for name in ('asset_id', 'observed_at'):
        _required_text(fields.get(name), 'fields.' + name)
    for value in fields.values():
        _required_text(value, 'fields source column')
    _date_config(mapping.get('date'))
    if 'recorded_at' in fields:
        _date_config(mapping.get('recorded_date', mapping['date']), 'recorded_date')
    if 'method' in mapping:
        _required_text(mapping['method'], 'method')
    if mapping.get('method_version') is not None and not isinstance(mapping['method_version'], str):
        raise ValueError('method_version must be text or null')
    metrics = mapping.get('metrics')
    if not isinstance(metrics, list) or not metrics:
        raise ValueError('metrics must be a nonempty list')
    codes = set()
    for metric in metrics:
        if not isinstance(metric, dict):
            raise ValueError('metric mapping must be an object')
        for name in ('code', 'value_field', 'target_unit'):
            _required_text(metric.get(name), 'metrics.' + name)
        if metric['code'] in codes:
            raise ValueError('metrics.code must be unique')
        codes.add(metric['code'])
        if ('unit_field' in metric) == ('raw_unit' in metric):
            raise ValueError('metric must have exactly one of unit_field or raw_unit')
        _required_text(metric.get('unit_field', metric.get('raw_unit')), 'metric unit')
        for field in ('raw_label_field', 'severity_field'):
            if field in metric:
                _required_text(metric[field], 'metrics.' + field)
        if metric['code'] == 'iri' and metric['target_unit'] != 'm/km':
            raise ValueError('iri target_unit must be m/km')
    nulls = mapping.get('null_values', [''])
    if not isinstance(nulls, list) or any(isinstance(v, (dict,list)) for v in nulls):
        raise ValueError('null_values must be a list of scalar missing-value markers')
    preserved = mapping.get('preserve_fields', [])
    if not isinstance(preserved, list) or any(not isinstance(f, str) or not f for f in preserved):
        raise ValueError('preserve_fields must be a list of field names')
    quality = mapping.get('quality')
    if quality is not None:
        if not isinstance(quality, dict):
            raise ValueError('quality must be an explicit mapping object')
        if not isinstance(quality.get('fields'), list) or not quality['fields'] or any(
                not isinstance(f, str) or not f for f in quality['fields']):
            raise ValueError('quality.fields must be nonempty source field names')
        if not isinstance(quality.get('valid_values'), list) or not quality['valid_values'] or any(
                not isinstance(v, str) or not v for v in quality['valid_values']):
            raise ValueError('quality.valid_values must be nonempty explicit source quality codes')
        _required_text(quality.get('basis'), 'quality.basis')
    component = mapping.get('component')
    if component is not None:
        if not isinstance(component, dict):
            raise ValueError('component must be an object')
        for name in ('id_field', 'type'):
            _required_text(component.get(name), 'component.' + name)
        if 'name_field' in component:
            _required_text(component['name_field'], 'component.name_field')
    return source, fields, metrics, nulls


def prepare_ltpp(path: Path, mapping: dict) -> ImportBatch:
    """Read an explicitly mapped export; never write, migrate, fetch or infer units."""
    try:
        mapping = json.loads(canonical_json(mapping))
    except (ValueError, TypeError) as exc:
        raise ValueError('mapping must be finite JSON') from exc
    source_info, fields, metrics, nulls = _mapping(mapping)
    path = Path(path)
    data, rows, errors = _read(path)
    source_id = source_info['id']
    source = {k: source_info[k] for k in ('id', 'kind', 'dataset_version', 'uri')}
    source['sha256'] = hashlib.sha256(data).hexdigest()
    meta = {'adapter_version': _ADAPTER_VERSION, 'mapping': mapping,
            'input_file': path.name, 'date': mapping['date'],
            'recorded_at_basis': ('explicit source recorded_at field' if 'recorded_at' in fields
                                  else 'source.downloaded_at: download/acquisition time, not observation or historical publication time'),
            'metric_mappings': [], 'records': [], 'duplicates': [],
            'maintenance_history': 'unknown',
            'limitations': ['Exported LTPP data do not establish JTG survey compliance.',
                            'Absent event rows do not establish absence of maintenance.']}
    entities = {'assets': [], 'components': [], 'inspections': [], 'observations': []}
    assets, components, seen = {}, {}, {}
    for line, row in rows:
        key = None
        try:
            key = _key(row, mapping['primary_key'])
            if key in seen:
                first_line, original = seen[key]
                if original != row:
                    errors.append({'file': path.name, 'line': line, 'first_line': first_line,
                                   'source_record_id': key, 'raw_row': row,
                                   'reason': 'Source primary key conflict with earlier row'})
                else:
                    meta['duplicates'].append({'file': path.name, 'line': line,
                                               'first_line': first_line, 'source_record_id': key})
                continue
            seen[key] = (line, row)
            external = str(_field(row, fields, 'asset_id', True))
            asset_id = _id(source_id, 'asset', external)
            asset_name = _field(row, fields, 'asset_name')
            asset = {'id': asset_id, 'asset_type': 'road', 'external_id': external,
                     'name': str(asset_name) if asset_name is not None else 'Exported road ' + external,
                     'source_id': source_id}
            component_id = None
            component = None
            config = mapping.get('component')
            if config is not None:
                external_component = _field(row, {'component_id': config['id_field']}, 'component_id', True)
                component_id = _id(source_id, 'component', [external, external_component])
                name = _field(row, {'component_name': config['name_field']}, 'component_name') if 'name_field' in config else None
                component = {'id': component_id, 'asset_id': asset_id,
                             'component_type': config['type'],
                             'name': str(name) if name is not None else str(external_component)}
            observed = _date(_field(row, fields, 'observed_at', True), mapping['date'], 'observed_at')
            recorded = (_date(_field(row, fields, 'recorded_at', True),
                              mapping.get('recorded_date', mapping['date']), 'recorded_at')
                        if 'recorded_at' in fields else
                        _date(source_info['downloaded_at'], {'precision': 'instant'}, 'downloaded_at'))
            inspection_id = _id(source_id, 'inspection', key)
            inspection = {'id': inspection_id, 'asset_id': asset_id, 'component_id': component_id,
                          'source_id': source_id, 'source_record_id': key,
                          'observed_at': observed, 'recorded_at': recorded,
                          'method': mapping.get('method', 'mapped-export'),
                          'method_version': mapping.get('method_version', _ADAPTER_VERSION)}
            for name in ('survey_batch_id','direction','lane'):
                value = _field(row, fields, name)
                if value is not None:
                    inspection[name] = str(value)
            for name in ('chainage_start_m','chainage_end_m','surveyed_length_m','surveyed_area_m2'):
                value = _field(row, fields, name)
                if value is not None and value not in nulls:
                    # Target-unit field names are explicit in the mapping; no conversions guessed.
                    inspection[name] = _number(value, name)
            prepared_observations, statuses = [], []
            for metric in metrics:
                if metric['value_field'] not in row:
                    raise ValueError('Mapped measurement field is absent: ' + metric['value_field'])
                raw = row[metric['value_field']]
                if isinstance(raw, (dict, list, bool)):
                    raise ValueError('Raw measurement must be a scalar numeric value or missing marker')
                if type(raw) is int and not -(2**63) <= raw < 2**63:
                    raise ValueError('Raw integer measurement exceeds SQLite signed 64-bit storage; original value retained in raw_row')
                unit = row.get(metric['unit_field']) if 'unit_field' in metric else metric['raw_unit']
                if unit is not None and not isinstance(unit, str):
                    raise ValueError('raw_unit requires text')
                value, quality, status, reason, formula = _normalize(raw, unit, metric, nulls)
                source_quality = mapping.get('quality')
                if quality == 'valid':
                    if source_quality is not None:
                        accepted = all(row.get(f) in source_quality['valid_values'] for f in source_quality['fields'])
                        if not accepted:
                            quality = 'unverified'
                    elif source_info['kind'] == 'ltpp':
                        quality = 'unverified'
                raw_label = row.get(metric.get('raw_label_field'))
                severity = row.get(metric.get('severity_field'))
                for field, label_value in (('raw_label', raw_label), ('severity_class', severity)):
                    if label_value is not None and not isinstance(label_value, str):
                        raise ValueError(f'{field} requires source text; original code retained in raw_row')
                prepared_observations.append({
                    'id': _id(source_id, 'observation', [key, metric['code']]),
                    'inspection_id': inspection_id, 'metric_code': metric['code'],
                    'raw_value': raw, 'raw_unit': unit, 'value': value,
                    'unit': metric['target_unit'] if status in ('direct','converted','missing') else None,
                    'raw_label': raw_label,
                    'standard_label': None, 'severity_class': severity,
                    'quality_flag': quality, 'missing_reason': reason})
                status_info = {'line': line, 'source_record_id': key, 'metric_code': metric['code'],
                               'status': status, 'raw_unit': unit, 'target_unit': metric['target_unit']}
                if formula:
                    status_info.update(formula=formula, basis=_CONVERSION_BASIS)
                statuses.append(status_info)
            _put(assets, asset, 'asset')
            if component:
                _put(components, component, 'component')
            entities['inspections'].append(inspection)
            entities['observations'].extend(prepared_observations)
            meta['metric_mappings'].extend(statuses)
            trace = {'line': line, 'source_record_id': key,
                     'original_observed_at': _field(row, fields, 'observed_at', True)}
            if 'recorded_at' in fields:
                trace['original_recorded_at'] = _field(row, fields, 'recorded_at', True)
            trace['preserved'] = {f: row[f] for f in mapping.get('preserve_fields', []) if f in row}
            if mapping.get('quality') is not None:
                trace['source_quality'] = {f: row.get(f) for f in mapping['quality']['fields']}
            meta['records'].append(trace)
        except (ValueError, TypeError) as exc:
            errors.append({'file': path.name, 'line': line, 'source_record_id': key,
                           'raw_row': row, 'reason': str(exc)})
    entities['assets'] = list(assets.values())
    entities['components'] = list(components.values())
    if mapping.get('history') is not None:
        _prepare_history(path, mapping['history'], source_id, assets, components, nulls, entities, meta, errors)
    source['units_description'] = canonical_json(meta)
    return _batch(source, entities, errors)


def _prepare_history(input_path, config, source_id, assets, components, nulls, entities, meta, errors):
    if not isinstance(config, dict):
        raise ValueError('history must be an object')
    keys = _primary_key(config)
    fields = config.get('fields')
    if not isinstance(fields, dict):
        raise ValueError('history.fields must be an object')
    for field in ('asset_id', 'action', 'performed_at'):
        _required_text(fields.get(field), 'history.fields.' + field)
    date = _date_config(config.get('date'), 'history.date')
    history_path = Path(_required_text(config.get('file'), 'history.file'))
    if not history_path.is_absolute():
        history_path = input_path.parent / history_path
    data, rows, read_errors = _read(history_path)
    errors.extend(read_errors)
    meta['history_file'] = {'file': history_path.name, 'sha256': hashlib.sha256(data).hexdigest()}
    meta['history_records'] = []
    meta['maintenance_history'] = 'events_present_coverage_unknown' if rows else 'unknown'
    prepared, seen = [], {}
    for line, row in rows:
        key = None
        try:
            key = _key(row, keys)
            if key in seen:
                first_line, original = seen[key]
                if original != row:
                    errors.append({'file': history_path.name,'line':line,'first_line':first_line,
                                   'source_record_id':key,'raw_row':row,'reason':'Source primary key conflict in maintenance history'})
                else:
                    meta['duplicates'].append({'file':history_path.name,'line':line,
                                               'first_line':first_line,'source_record_id':key})
                continue
            seen[key] = (line, row)
            external = str(_field(row, fields, 'asset_id', True))
            asset_id = _id(source_id, 'asset', external)
            if asset_id not in assets:
                raise ValueError('History asset has no mapped observation/asset record: ' + external)
            component_external = _field(row, fields, 'component_id')
            component_id = (_id(source_id, 'component', [external, component_external])
                            if component_external is not None else None)
            if component_id is not None and component_id not in components:
                raise ValueError('History component has no mapped component record')
            performed = _date(_field(row, fields, 'performed_at', True), date, 'performed_at')
            action = _required_text(_field(row, fields, 'action', True), 'history action')
            cost = _field(row, fields, 'actual_cost')
            cost = None if cost is None or cost in nulls else _number(cost, 'actual_cost')
            currency = _field(row, fields, 'currency')
            currency = 'unknown' if currency is None or currency in nulls else str(currency)
            if cost is not None and currency.strip().casefold() in ('', 'unknown'):
                raise ValueError('actual_cost requires an explicit known currency')
            source_key = canonical_json(['history', json.loads(key)])
            prepared.append({'id': _id(source_id, 'maintenance', source_key),
                             'candidate_id': 'historical:' + source_id + ':' + source_key,
                             'source_id': source_id, 'source_record_id': source_key,
                             'asset_id': asset_id, 'component_id': component_id,
                             'action': action, 'performed_at': performed,
                             'actual_cost': cost, 'currency': currency, 'status': 'performed',
                             'assumptions_json': {'kind': 'imported_historical_event',
                                                  'date_precision': date['precision'],
                                                  'maintenance_coverage': 'unknown',
                                                  'cost': 'unknown' if cost is None else 'source_reported',
                                                  'effect': 'unknown'}})
            meta['history_records'].append({'line': line,'source_record_id': source_key,
                                             'original_performed_at': _field(row, fields, 'performed_at', True),
                                             'preserved': {f: row[f] for f in config.get('preserve_fields', []) if f in row}})
        except (ValueError, TypeError) as exc:
            errors.append({'file':history_path.name,'line':line,'source_record_id':key,
                           'raw_row':row,'reason':str(exc)})
    entities['maintenance_history'] = prepared


def prepare_legacy(storage) -> ImportBatch:
    """Read existing legacy records in one read transaction; create pending links only.

    No LocalStorage construction occurs here: its initializer can modify a database.
    ``storage`` only needs the existing db_path attribute.
    """
    path = Path(storage.db_path).resolve()
    links, metadata = [], []
    conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('BEGIN')
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, kind in (('inspections','inspection'), ('decisions','maintenance'), ('ai_analyses','assessment')):
            if table not in existing:
                continue
            rows = [dict(row) for row in conn.execute('SELECT * FROM ' + table + ' ORDER BY id')]
            metadata.append({'table':table,'count':len(rows),'records_hash':content_hash(rows)})
            for row in rows:
                links.append({'legacy_table':table,'legacy_id':str(row['id']),
                              'entity_type':kind,'entity_id':None})
        conn.commit()
    finally:
        conn.close()
    # Hash the logical read snapshot, not the SQLite file: WAL bytes can contain
    # committed records absent from the main file, and infra tables may later change.
    digest = content_hash(metadata)
    source = {'id':'legacy:' + content_hash([str(path), digest])[:32], 'kind':'legacy',
              'dataset_version':'legacy-read-snapshot-v1', 'uri':path.as_uri(),
              'units_description':canonical_json({'adapter_version':_ADAPTER_VERSION,
                  'legacy_snapshot_hash':digest, 'legacy_tables':metadata,
                  'maintenance_history':'unknown',
                  'limitations':['Pending links are not physical measurements or performed maintenance.',
                                 'Original records remain in legacy tables; confidence is not IRI or PCI.']})}
    return _batch(source, {'legacy_links':links})


def generate_demo(seed: int, assets: int) -> ImportBatch:
    """Generate valid synthetic longitudinal examples; no training or real evidence."""
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError('seed must be a signed 64-bit integer')
    if type(assets) is not int or not 3 <= assets <= 10000:
        raise ValueError('assets must be an integer between 3 and 10000 to include road/bridge/tunnel')
    rng = random.Random(seed)
    source_id = f'simulated:demo-v1:{seed}:{assets}'
    source = {'id':source_id, 'kind':'simulated','dataset_version':'synthetic-demo-v1',
              'uri':'urn:infrapilot:synthetic:demo-v1', 'seed':seed,
              'units_description':canonical_json({'generator_version':'demo-v1',
                  'seed':seed,'assets':assets,'maintenance_history':'unknown',
                  'limitations':['All values are simulated and not real-data validation.',
                                 'Bridge/tunnel observations are synthetic raw defect quantities, not JTG grades.'],
                  'anomalies':{'unknown_unit':'normalized null and invalid',
                               'missing':'normalized null and missing',
                               'duplicates':'first complete inspection/observation repeated exactly'}})}
    entities = {'assets':[],'components':[],'inspections':[],'observations':[]}
    for n in range(assets):
        kind = ('road','bridge','tunnel')[n % 3]
        asset_id = _id(source_id,'asset',n)
        component_id = _id(source_id,'component',n)
        entities['assets'].append({'id':asset_id,'asset_type':kind,'name':f'Simulated {kind} {n+1}',
                                   'external_id':f'SYNTHETIC-{n+1}','source_id':source_id})
        entities['components'].append({'id':component_id,'asset_id':asset_id,
                                       'component_type':{'road':'pavement','bridge':'deck','tunnel':'lining'}[kind],
                                       'name':f'Simulated {kind} component'})
        base = rng.uniform(1,3)
        for year in range(2023,2027):
            record_key = f'SYNTHETIC-{n+1}-{year}'
            inspection_id = _id(source_id,'inspection',record_key)
            entities['inspections'].append({'id':inspection_id,'asset_id':asset_id,'component_id':component_id,
                'survey_batch_id':f'SYNTHETIC-SURVEY-{year}','observed_at':f'{year}-01-15T00:00:00+00:00',
                'recorded_at':f'{year}-01-16T00:00:00+00:00','method':'simulated','method_version':'demo-v1',
                'source_id':source_id,'source_record_id':record_key})
            raw = round(base + (year-2023)*0.2 + rng.uniform(-0.05,0.05), 4)
            unit = 'm/km' if kind == 'road' else 'mm'
            quality, reason = 'valid', None
            if n == 0 and year == 2024:
                raw, quality, reason = None, 'missing', 'Simulated missing measurement'
            if n == 1 and year == 2025:
                unit, quality, reason = 'bananas', 'invalid', 'Simulated incompatible raw unit: bananas'
            entities['observations'].append({'id':_id(source_id,'observation',record_key),
                'inspection_id':inspection_id,'metric_code':'iri' if kind=='road' else 'crack_width',
                'raw_value':raw,'raw_unit':unit,'value':raw if quality=='valid' else None,
                'unit':unit if quality=='valid' else None,'raw_label':'simulated raw defect subtype',
                'standard_label':None,'quality_flag':quality,'missing_reason':reason})
    entities['inspections'].append(dict(entities['inspections'][0]))
    entities['observations'].append(dict(entities['observations'][0]))
    return _batch(source, entities)
