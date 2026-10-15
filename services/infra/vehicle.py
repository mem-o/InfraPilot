"""Offline CSV/JSONL vehicle previews and chronological replay, never DB writes.

The recording contract is explicit. These adapters do not certify equipment,
classify JTG distress, convert detector confidence to measurements, fetch media,
or infer a coordinate system. A batch with any quarantined row cannot be applied.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
import mimetypes
import re
from pathlib import Path, PureWindowsPath

from services.infra.contracts import ImportBatch, canonical_json, content_hash
from services.infra.imports import _batch, _date, _date_config, _id, _read, _required_text

VERSION = 'vehicle-recording/1'
_FIELDS = ('source_record_id observed_at asset_id asset_type component_id component_type '
           'longitude latitude crs chainage chainage_unit direction lane metric value unit '
           'quality evidence_path media_captured_at raw_label raw_severity calibration_status '
           'calibration_ref record_kind').split()
_REQUIRED = ('source_record_id', 'observed_at', 'asset_id', 'asset_type', 'component_id',
             'component_type', 'metric', 'value', 'unit', 'quality', 'record_kind', 'calibration_status')
# Exact international-inch/mile definition; all other factors are SI prefixes.
_UNITS = {
    'iri': ('m/km', {'m/km': 1, 'in/mile': 25.4 / 1609.344}),
    'crack_width': ('mm', {'mm': 1, 'cm': 10, 'm': 1000}),
    'rut_depth': ('mm', {'mm': 1, 'cm': 10, 'm': 1000}),
    'distress_area': ('m2', {'m2': 1, 'cm2': .0001}),
    'distress_length': ('m', {'m': 1, 'cm': .01, 'mm': .001}),
}


def _missing(value):
    return value is None or value == ''


def _finite(value, label, *, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (str, float, int)):
        raise ValueError(f'{label} must be a finite number')
    try:
        number = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f'{label} must be a finite number') from exc
    if not math.isfinite(number) or (nonnegative and number < 0):
        raise ValueError(f'{label} must be finite' + (' and nonnegative' if nonnegative else ''))
    return number


def _configuration(mapping):
    try:
        config = json.loads(canonical_json(mapping))
    except (TypeError, ValueError) as exc:
        raise ValueError('mapping must be finite JSON') from exc
    if not isinstance(config, dict) or type(config.get('mapping_version')) is not int or config['mapping_version'] != 1:
        raise ValueError('mapping_version must be 1')
    source = config.get('source')
    if not isinstance(source, dict) or source.get('kind') not in ('vehicle', 'simulated'):
        raise ValueError('source.kind must explicitly identify vehicle or simulated input')
    for key in ('id', 'dataset_version', 'uri', 'acquired_at'):
        _required_text(source.get(key), 'source.' + key)
    _date(source['acquired_at'], {'precision': 'instant'}, 'acquired_at')
    fields = config.get('fields')
    if not isinstance(fields, dict) or set(fields) - set(_FIELDS):
        raise ValueError('fields must map supported canonical names to source columns')
    for key in _REQUIRED:
        _required_text(fields.get(key), 'fields.' + key)
    for value in fields.values():
        _required_text(value, 'source column')
    _date_config(config.get('date'))
    if 'format' in config['date']:
        # Consume escaped %% as a token so literal %%H cannot pretend to be %H.
        directives = {m.group(1) for m in re.finditer(r'%(.)', config['date']['format'])} - {'%'}
        if not {'Y', 'm', 'd', 'H', 'M', 'S'} <= directives or directives - {'Y', 'm', 'd', 'H', 'M', 'S', 'f', 'z'}:
            raise ValueError('Vehicle timestamp format requires explicit numeric Y,m,d,H,M,S; only optional f,z are supported')
    if config['date']['precision'] == 'day':
        raise ValueError('Vehicle capture timestamps require second or instant precision')
    if type(config.get('media_tolerance_seconds', 1)) not in (float, int):
        raise ValueError('media_tolerance_seconds must be numeric')
    tolerance = _finite(config.get('media_tolerance_seconds', 1), 'media_tolerance_seconds', nonnegative=True)
    if tolerance > 60:
        raise ValueError('media_tolerance_seconds must be at most 60')
    return config


def _timestamp(value, config, label):
    if 'format' not in config and (not isinstance(value, str) or not re.search(r'[T ]\d{2}:\d{2}:\d{2}', value)):
        raise ValueError(label + ' requires an explicit clock time including seconds')
    return _date(value, config, label)


def _media(path, record, config, source_id):
    value = record.get('evidence_path')
    captured = record.get('media_captured_at')
    if not _missing(captured):
        captured = _timestamp(captured, config['date'], 'media_captured_at')
        delta = abs((datetime.fromisoformat(captured) - datetime.fromisoformat(record['observed_at'])).total_seconds())
        if delta > config.get('media_tolerance_seconds', 1):
            raise ValueError('Media capture time is outside the observation alignment tolerance')
    else:
        captured = None
    if _missing(value):
        if captured is not None:
            raise ValueError('media_captured_at requires evidence_path')
        return None, 'not_provided', None
    _required_text(value, 'evidence_path')
    relative = Path(value)
    if (relative.is_absolute() or PureWindowsPath(value).drive or '\\' in value
            or '..' in relative.parts or ':' in value):
        raise ValueError('evidence_path must stay inside the recording directory')
    root = path.parent.resolve()
    media = (root / relative).resolve()
    if not media.is_relative_to(root):
        raise ValueError('evidence_path escapes the recording directory')
    if not media.exists():
        return None, 'missing', captured
    if not media.is_file():
        raise ValueError('evidence_path must identify a file')
    digest = hashlib.sha256(media.read_bytes()).hexdigest()
    evidence = {'id': _id(source_id, 'evidence', [relative.as_posix(), captured, digest]),
                'source_id': source_id, 'relative_path': relative.as_posix(), 'sha256': digest,
                'media_type': mimetypes.guess_type(value)[0] or 'application/octet-stream',
                'capture_time': captured}
    return evidence, 'available' if captured else 'available_time_unverified', captured


def _record(path, raw, line, config):
    fields, source = config['fields'], config['source']
    record = {key: raw.get(column) for key, column in fields.items()}
    for key in _REQUIRED:
        if fields[key] not in raw:
            raise ValueError('Mapped field is absent: ' + fields[key])
        if key != 'value':
            _required_text(record.get(key), key)
    for key, value in record.items():
        if isinstance(value, (list, dict, bool)):
            raise ValueError(key + ' requires a scalar source value')
    for key in ('raw_label', 'raw_severity', 'calibration_ref', 'direction', 'lane'):
        if not _missing(record.get(key)):
            _required_text(record[key], key)
    if record['asset_type'] not in ('road', 'bridge', 'tunnel'):
        raise ValueError('asset_type must be road, bridge or tunnel')
    if record['record_kind'] not in ('measurement', 'detector_candidate'):
        raise ValueError('record_kind must be measurement or detector_candidate')
    if record['quality'] not in ('valid', 'unverified', 'invalid', 'missing'):
        raise ValueError('quality must be valid, unverified, invalid or missing')
    if record['calibration_status'] not in ('calibrated', 'uncalibrated', 'unknown'):
        raise ValueError('calibration_status must be calibrated, uncalibrated or unknown')
    record['original_observed_at'] = record['observed_at']
    record['observed_at'] = _timestamp(record['observed_at'], config['date'], 'observed_at')
    geo = [record.get(key) for key in ('longitude', 'latitude', 'crs')]
    if any(not _missing(v) for v in geo):
        if any(_missing(v) for v in geo) or record['crs'] not in ('EPSG:4326', 'WGS84'):
            raise ValueError('Coordinates require longitude, latitude and explicit EPSG:4326/WGS84')
        record['longitude'] = _finite(record['longitude'], 'longitude')
        record['latitude'] = _finite(record['latitude'], 'latitude')
        if not -180 <= record['longitude'] <= 180 or not -90 <= record['latitude'] <= 90:
            raise ValueError('Longitude/latitude outside valid EPSG:4326 range')
        record['crs'] = 'EPSG:4326'
    chainage = record.get('chainage')
    if not _missing(chainage):
        if record.get('chainage_unit') not in ('m', 'km'):
            raise ValueError('chainage_unit must be m or km')
        record['chainage_m'] = _finite(chainage, 'chainage', nonnegative=True) * (1000 if record['chainage_unit'] == 'km' else 1)
        if not math.isfinite(record['chainage_m']):
            raise ValueError('Converted chainage overflow')
        for key in ('direction', 'lane'):
            _required_text(record.get(key), key)
    elif not any(not _missing(v) for v in geo):
        raise ValueError('A complete coordinate or chainage/direction/lane location is required')
    elif not _missing(record.get('chainage_unit')):
        raise ValueError('chainage_unit requires a chainage')
    evidence, media_status, captured = _media(path, record, config, source['id'])
    record.update(evidence_status=media_status, media_captured_at=captured,
                  evidence_id=evidence['id'] if evidence else None, raw_metric=record['metric'])
    value, unit, quality, reason = None, None, 'unverified', None
    raw_value = record['value']
    if type(raw_value) is int and not -(2**63) <= raw_value < 2**63:
        raise ValueError('Raw integer exceeds SQLite signed 64-bit storage')
    if record['record_kind'] == 'detector_candidate':
        if not _missing(raw_value):
            _finite(raw_value, 'candidate value', nonnegative=True)
        metric = 'detector_candidate'
        reason = 'Detector candidate is not calibrated physical quantity or normative severity'
        conversion = None
    else:
        metric = record['metric']
        if metric not in _UNITS or record['unit'] not in _UNITS[metric][1]:
            raise ValueError('Unknown metric or incompatible unit')
        unit, factors = _UNITS[metric]
        factor = factors[record['unit']]
        conversion = {'factor': factor, 'raw_unit': record['unit'], 'target_unit': unit,
                      'basis': 'SI prefixes; exact international inch=0.0254 m and mile=1609.344 m'}
        if _missing(raw_value):
            quality, reason = 'missing', 'Source measurement is missing'
        else:
            value = _finite(raw_value, 'value', nonnegative=True) * factor
            if not math.isfinite(value):
                raise ValueError('Converted measurement overflow')
            if record['quality'] == 'missing':
                raise ValueError('Nonmissing measurement conflicts with quality=missing')
            quality = record['quality']
            if quality == 'valid' and (record['calibration_status'] != 'calibrated'
                    or _missing(record.get('calibration_ref')) or media_status in ('missing', 'available_time_unverified')):
                quality = 'unverified'
            if quality != 'valid':
                reason = 'Source quality, calibration or media evidence is not verified'
    key = record['source_record_id']
    asset_id = _id(source['id'], 'asset', record['asset_id'])
    component_id = _id(source['id'], 'component', [record['asset_id'], record['component_id']])
    inspection_id = _id(source['id'], 'inspection', key)
    asset = {'id': asset_id, 'source_id': source['id'], 'asset_type': record['asset_type'],
             'external_id': record['asset_id'], 'name': record['asset_id']}
    component = {'id': component_id, 'asset_id': asset_id, 'component_type': record['component_type'],
                 'name': record['component_id']}
    record.update(line=line, asset_ref=asset_id, component_ref=component_id,
                  inspection_ref=inspection_id, normalized_value=value, normalized_unit=unit,
                  quality_flag=quality, conversion=conversion, raw_value=raw_value,
                  raw_unit=record['unit'], raw_quality=record['quality'],
                  metric=metric, value=value, unit=unit, quality=quality)
    inspection = {'id': inspection_id, 'source_id': source['id'], 'source_record_id': key,
                  'asset_id': asset_id, 'component_id': component_id, 'observed_at': record['observed_at'],
                  'recorded_at': _date(source['acquired_at'], {'precision':'instant'}, 'acquired_at'),
                  'method': VERSION, 'method_version': VERSION,
                  'direction': record.get('direction') or None, 'lane': record.get('lane') or None,
                  'chainage_start_m': record.get('chainage_m'),
                  'survey_metadata_json': {'vehicle': record}}
    observation = {'id': _id(source['id'], 'observation', key), 'inspection_id': inspection_id,
                   'metric_code': metric, 'raw_value': raw_value, 'raw_unit': record['raw_unit'],
                   'value': value, 'unit': unit, 'quality_flag': quality, 'missing_reason': reason,
                   'raw_label': record.get('raw_label'), 'standard_label': None, 'severity_class': None,
                   'calibration_ref': record.get('calibration_ref') or None,
                   'evidence_id': record['evidence_id']}
    record['raw_row'] = raw
    return asset, component, inspection, observation, evidence, record


def prepare_vehicle(path: Path, *, mapping: dict) -> ImportBatch:
    """Prepare an immutable-hashed preview; errors quarantine rows and block apply."""
    config = _configuration(mapping)
    path = Path(path)
    data, rows, errors = _read(path)
    grouped = {}
    for line, raw in rows:
        key = raw.get(config['fields']['source_record_id'])
        # Invalid keys go to the normal row validator instead of becoming dict keys.
        group_key = key if isinstance(key, str) and key else ('invalid', line)
        grouped.setdefault(group_key, []).append((line, raw))
    entities = {key: [] for key in ('assets', 'components', 'evidence', 'inspections', 'observations')}
    assets, components, evidence_records = {}, {}, {}
    metadata = {'adapter_version': VERSION, 'mapping': config, 'input_file': path.name,
                'records': [], 'duplicates': [], 'maintenance_coverage': 'unknown',
                'limitations': ['Recorded file replay is not genuine vehicle protocol acceptance.',
                    'No bridge/tunnel specialized assessment algorithm or normative classification is provided.']}
    for group in grouped.values():
        if any(canonical_json(raw) != canonical_json(group[0][1]) for _, raw in group):
            errors.extend({'file': path.name, 'line': line, 'raw_row': raw,
                           'reason': 'Conflicting source_record_id; all occurrences quarantined'} for line, raw in group)
            continue
        line, raw = group[0]
        try:
            asset, component, inspection, observation, evidence, trace = _record(path, raw, line, config)
            for target, item, name in ((assets, asset, 'asset'), (components, component, 'component')):
                if item['id'] in target and target[item['id']] != item:
                    raise ValueError('Conflicting ' + name + ' definition')
            assets[asset['id']] = asset
            components[component['id']] = component
            if evidence:
                evidence_records[evidence['id']] = evidence
            entities['inspections'].append(inspection)
            entities['observations'].append(observation)
            metadata['records'].append(trace)
            metadata['duplicates'].extend({'line': duplicate_line, 'first_line': line,
                'source_record_id': trace['source_record_id']} for duplicate_line, _ in group[1:])
        except (ValueError, TypeError, OSError) as exc:
            errors.append({'file': path.name, 'line': line, 'raw_row': raw, 'reason': str(exc)})
    entities['assets'] = list(assets.values())
    entities['components'] = list(components.values())
    entities['evidence'] = list(evidence_records.values())
    source = {key: config['source'][key] for key in ('id', 'kind', 'dataset_version', 'uri')}
    source.update(sha256=hashlib.sha256(data).hexdigest(), units_description=canonical_json(metadata))
    return _batch(source, entities, errors)


def replay_vehicle(path: Path, *, on_record, mapping: dict | None = None) -> dict:
    """Replay valid canonical observations in UTC order, without sleeping or writing.

    Without a mapping, canonical column names and explicit instant timestamps are
    required. This convenience replay is always tagged simulated, never vehicle.
    Callbacks receive detached records. Callback failures propagate to the caller.
    """
    path = Path(path)
    if mapping is None:
        mapping = {'mapping_version': 1, 'source': {'id': 'canonical-replay', 'kind': 'simulated',
            'dataset_version': VERSION, 'uri': 'synthetic:canonical-replay',
            'acquired_at': '1970-01-01T00:00:00Z'}, 'fields': {key:key for key in _FIELDS},
            'date': {'precision':'instant'}}
    if not callable(on_record):
        raise ValueError('on_record must be callable')
    batch = prepare_vehicle(path, mapping=mapping)
    metadata = json.loads(batch.source['units_description'])
    records = sorted(metadata['records'], key=lambda row: (datetime.fromisoformat(row['observed_at']), row['source_record_id']))
    start = datetime.fromisoformat(records[0]['observed_at']) if records else None
    for record in records:
        item = deepcopy(record)
        item['elapsed_seconds'] = (datetime.fromisoformat(item['observed_at']) - start).total_seconds()
        on_record(item)
    return {'source_kind': batch.source['kind'], 'batch_id': batch.id, 'content_hash': batch.content_hash,
            'emitted': len(records), 'rejected': len(batch.errors), 'errors': batch.errors,
            'duplicates': len(metadata['duplicates']), 'scope': 'offline_recorded_replay'}
