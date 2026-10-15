"""Pure, deterministic RQI/PCI snapshots with explicit physical evidence gates.

No schema migration, registry insertion, analysis save or other business write is
performed here. External survey acceptance references are inputs, not a claim
that this application certified the apparatus or classified detector images.
"""
from collections import Counter
import json
import math

from services.infra.contracts import AssessmentResult, canonical_json, content_hash
from services.infra.standards import (
    ALGORITHM_VERSION, ROAD_CLASSES, PAVEMENT_TYPES, get_standard, distress_rules,
    rqi_score, pci_score,
)

_SCOPE_FIELDS = ('source_id','survey_batch_id','observed_at','direction','lane',
                 'chainage_start_m','chainage_end_m','surveyed_length_m','surveyed_area_m2')
_METRICS = frozenset(('RQI','PCI','PQI','MQI'))


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return {}
    return value if isinstance(value, dict) else {}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value, *, positive=False):
    return type(value) in (int,float) and math.isfinite(value) and value >= 0 and (not positive or value > 0)


def _observation_errors(row, metric):
    errors = []
    if row['quality_flag'] != 'valid': errors.append(f'{metric}:quality:{row["id"]}')
    if not _number(row['value']): errors.append(f'{metric}:quantity:{row["id"]}')
    if row['missing_reason']: errors.append(f'{metric}:missing_reason:{row["id"]}')
    if not _text(row['calibration_ref']): errors.append(f'{metric}:calibration_ref:{row["id"]}')
    return errors


def _scope_errors(inspection, road_class):
    errors=[]
    metadata = _object(inspection['survey_metadata_json'])
    for field in ('survey_batch_id','direction','lane'):
        if not _text(inspection[field]): errors.append(f'survey:{field}')
    direction = inspection['direction']
    if direction not in ('up','down') and not (direction == 'combined' and road_class in ('class_ii','class_iii','class_iv')):
        errors.append('survey:direction_convention')
    start, end, length = (inspection[x] for x in ('chainage_start_m','chainage_end_m','surveyed_length_m'))
    if not all(_number(x) for x in (start,end)) or not _number(length,positive=True) or end <= start:
        errors.append('survey:physical_extent')
    elif not math.isclose(end-start,length,rel_tol=0,abs_tol=1e-6):
        errors.append('survey:length_extent_mismatch')
    elif not math.isclose(length,1000,rel_tol=0,abs_tol=1e-6) and not _text(metadata.get('unit_exception_ref')):
        errors.append('survey:1000m_unit_exception_ref')
    if metadata.get('scope_verified') is not True or not _text(metadata.get('scope_ref')):
        errors.append('survey:scope_verification')
    return errors


def _candidate_errors(row, inspection):
    """Survey eligibility is physical input validity, not metric completeness.

    An incomplete set of valid distress categories remains a candidate survey;
    it cannot be completed from an older batch. Rejected/nonphysical data cannot
    move the latest-valid cutoff or create duplicate/lane ambiguity.
    """
    code=row['metric_code'].casefold()
    metric='RQI' if code=='iri' else 'PCI'
    errors=_observation_errors(row,metric)
    method=inspection['method']
    if code=='iri':
        if row['unit']!='m/km': errors.append('RQI:unit_m/km')
        if method not in ('manual','automated','profile'): errors.append('RQI:physical_profile_method')
        iri=_object(_object(inspection['survey_metadata_json']).get('iri'))
        for key in ('profile_device','valid_operating_range','main_travel_lane'):
            if iri.get(key) is not True: errors.append('RQI:'+key)
        for key in ('measurement_ref','equipment_compliance_ref'):
            if not _text(iri.get(key)): errors.append('RQI:'+key)
    elif code=='distress_quantity':
        if method not in ('manual','automated'): errors.append('PCI:physical_survey_method')
        units=('grid_count',) if method=='automated' else ('m','m2')
        if row['unit'] not in units: errors.append('PCI:physical_quantity_unit')
    else:
        errors.append('survey:nonphysical_metric:'+row['id'])
    return errors


def _select_survey(snapshot, component):
    observations=snapshot['observations']
    groups={}
    excluded_inspections=[]
    excluded_observations=[]
    for inspection in snapshot['inspections']:
        own=[row for row in observations if row['inspection_id']==inspection['id']]
        scope_errors=_scope_errors(inspection,component['road_class'])
        valid=[]
        candidates=[]
        diagnostics=[]
        for row in own:
            errors=_candidate_errors(row,inspection)
            if errors:
                excluded_observations.append({'id':row['id'],'inspection_id':inspection['id'],'reasons':errors})
                diagnostics.extend(errors)
            else:
                candidates.append(row)
            # Quality-rejected observations never become duplicates or inputs.
            # Other invalid physical values remain diagnostic candidates only;
            # the metric gate refuses a value rather than silently dropping a
            # required category and treating its quantity as zero.
            if row['quality_flag']=='valid': valid.append(row)
        if scope_errors or not candidates:
            excluded_inspections.append({'id':inspection['id'], 'reasons':scope_errors or (
                diagnostics or ['survey:no_valid_physical_observation'])})
            continue
        key=tuple(inspection[field] for field in _SCOPE_FIELDS)
        group=groups.setdefault(key,{'inspections':[],'observations':[]})
        group['inspections'].append(inspection)
        group['observations'].extend(valid)
    snapshot['excluded_inspections']=excluded_inspections
    snapshot['excluded_observations']=excluded_observations
    if not groups:
        reasons=['survey:no_valid_physical_survey']
        reasons.extend(reason for row in excluded_inspections for reason in row['reasons'])
        return [],[],reasons
    latest=max(key[2] for key in groups)
    candidates=[group for key,group in groups.items() if key[2]==latest]
    if len(candidates)!=1:
        return [],[],['survey:ambiguous_latest_scope']
    chosen=candidates[0]
    return chosen['inspections'],chosen['observations'],[]


def _rqi(rows, inspections, component):
    missing=[]
    iri_rows=[row for row in rows if row['metric_code'].casefold() == 'iri']
    if len(iri_rows) != 1:
        return {'status':'insufficient_data'}, ['RQI:IRI' if not iri_rows else 'RQI:ambiguous_IRI']
    row = iri_rows[0]
    inspection=inspections[row['inspection_id']]
    metadata=_object(_object(inspection['survey_metadata_json']).get('iri'))
    missing.extend(_observation_errors(row,'RQI'))
    if row['unit'] != 'm/km': missing.append('RQI:unit_m/km')
    if inspection['method'] not in ('manual','automated','profile'): missing.append('RQI:physical_profile_method')
    for key in ('complete','profile_device','valid_operating_range','main_travel_lane'):
        if metadata.get(key) is not True: missing.append('RQI:'+key)
    if metadata.get('aggregation') != 'unit_mean': missing.append('RQI:unit_mean')
    if metadata.get('sample_interval_m') != 10: missing.append('RQI:10m_statistics')
    for key in ('measurement_ref','equipment_compliance_ref'):
        if not _text(metadata.get(key)): missing.append('RQI:'+key)
    if missing: return {'status':'insufficient_data'}, missing
    result=rqi_score(row['value'],road_class=component['road_class'],pavement_type=component['pavement_type'])
    result.update({'status':'complete','observation_ids':[row['id']], 'inspection_ids':[row['inspection_id']]})
    return result, []


def _pci(rows, inspections, component):
    missing=[]
    distress=[row for row in rows if row['metric_code'].casefold() == 'distress_quantity']
    if not distress:
        return {'status':'insufficient_data'}, ['PCI:complete_distress_survey']
    methods={inspections[row['inspection_id']]['method'] for row in distress}
    if len(methods) != 1 or next(iter(methods)) not in ('manual','automated'):
        return {'status':'insufficient_data'}, ['PCI:physical_survey_method']
    method=next(iter(methods))
    rules=distress_rules(component['pavement_type'],method=method)
    owners={row['inspection_id'] for row in distress}
    area=inspections[distress[0]['inspection_id']]['surveyed_area_m2']
    if not _number(area,positive=True): missing.append('PCI:surveyed_area_m2')
    metadata_blocks=[]
    for ident in sorted(owners):
        inspection=inspections[ident]
        metadata=_object(inspection['survey_metadata_json'])
        pci=_object(metadata.get('pci'))
        metadata_blocks.append(pci)
        for key in ('complete','classification_verified'):
            if pci.get(key) is not True: missing.append('PCI:'+key)
        for key in ('classification_ref','measurement_ref','overlap_ref','acceptance_ref'):
            if not _text(pci.get(key)): missing.append('PCI:'+key)
        expected_overlap = 'highest_weight_resolved' if method=='manual' else 'per_category_grid_counts'
        if pci.get('overlap_policy') != expected_overlap: missing.append('PCI:overlap_policy')
        width=metadata.get('survey_width_m')
        if not _number(width,positive=True):
            missing.append('PCI:survey_width_m')
        elif _number(area,positive=True) and not math.isclose(area, inspection['surveyed_length_m']*width,rel_tol=1e-9,abs_tol=1e-6):
            missing.append('PCI:survey_area_extent_mismatch')
        if method=='manual':
            if pci.get('all_travel_lanes') is not True: missing.append('PCI:all_travel_lanes')
        else:
            if pci.get('main_travel_lane') is not True: missing.append('PCI:main_travel_lane')
            if pci.get('grid_size_m') != .1: missing.append('PCI:calibrated_0.1m_grid')
            if pci.get('sample_interval_m') != 10: missing.append('PCI:10m_statistics')
            if pci.get('longitudinal_continuous') is not True: missing.append('PCI:longitudinal_continuous')
            if not _text(pci.get('equipment_compliance_ref')): missing.append('PCI:equipment_compliance_ref')
            coverage=pci.get('transverse_coverage_fraction')
            if not _number(coverage) or not .7 <= coverage <= 1: missing.append('PCI:transverse_coverage')
            resolution=pci.get('crack_resolution_mm')
            if not _number(resolution,positive=True) or resolution > 1: missing.append('PCI:crack_resolution')
            accuracy=pci.get('recognition_accuracy')
            minimum=.95 if component['road_class']=='expressway' else .9
            if not _number(accuracy) or not minimum <= accuracy <= 1: missing.append('PCI:recognition_accuracy')
    if len({canonical_json(block) for block in metadata_blocks}) != 1:
        missing.append('PCI:inconsistent_survey_acceptance')
    mapped={}
    applicable_keys={(rule['label'],rule['severity']) for rule in rules}
    for row in distress:
        key=(row['standard_label'],row['severity_class'])
        if key not in applicable_keys:
            missing.append(f'PCI:unsupported_category:{row["id"]}')
        mapped.setdefault(key,[]).append(row)
    terms=[]
    for rule in rules:
        matches=mapped.get((rule['label'],rule['severity']),[])
        if len(matches)!=1:
            missing.append(f'PCI:{"missing" if not matches else "duplicate"}_category:{rule["label"]}:{rule["severity"]}')
            continue
        row=matches[0]
        errors=_observation_errors(row,'PCI')
        if row['unit'] not in rule['allowed_units']: errors.append(f'PCI:unit:{row["id"]}')
        if method=='automated' and _number(row['value']) and row['value'] != int(row['value']):
            errors.append(f'PCI:integer_grid_count:{row["id"]}')
        missing.extend(errors)
        if errors: continue
        factor=.01 if method=='automated' else (rule['length_width_m'] if row['unit']=='m' else 1)
        physical_area=row['value']*factor
        weighted=physical_area*rule['coefficient']
        if not _number(weighted) or not _number(physical_area):
            missing.append(f'PCI:nonfinite_area:{row["id"]}')
            continue
        if _number(area,positive=True) and physical_area > area + 1e-6:
            missing.append(f'PCI:damage_outside_survey_area:{row["id"]}')
            continue
        terms.append({'label':rule['label'],'severity':rule['severity'], 'observation_id':row['id'],
            'inspection_id':row['inspection_id'], 'quantity':row['value'],'quantity_unit':row['unit'],
            'area_factor':factor,'area_m2':physical_area,'coefficient':rule['coefficient'], 'weighted_area_m2':weighted})
    try:
        weighted=math.fsum(term['weighted_area_m2'] for term in terms)
        physical_total=math.fsum(term['area_m2'] for term in terms) if method=='manual' else None
    except OverflowError:
        return {'status':'insufficient_data','method':method,'available_terms':terms}, missing+['PCI:nonfinite_survey_total']
    if method=='manual' and _number(area,positive=True) and physical_total > area+1e-6:
        missing.append('PCI:manual_overlap_totals_exceed_survey_area')
    if missing:
        return {'status':'insufficient_data','method':method,'available_terms':terms,
                'available_weighted_area_m2':weighted}, missing
    try:
        result=pci_score(weighted,surveyed_area_m2=area,pavement_type=component['pavement_type'],road_class=component['road_class'])
    except ValueError:
        return {'status':'insufficient_data'}, ['PCI:invalid_computed_damage_ratio']
    result.update({'status':'complete','method':method,'terms':terms,
        'observation_ids':[term['observation_id'] for term in terms], 'inspection_ids':sorted(owners)})
    return result, []


def assess_condition(repo, component_id: str, *, as_of: str, standard_id: str,
                     metrics: list[str]) -> AssessmentResult:
    if not isinstance(metrics,list) or not metrics or any(not isinstance(x,str) or x not in _METRICS for x in metrics) or len(set(metrics)) != len(metrics):
        raise ValueError('metrics requires unique supported names RQI/PCI/PQI/MQI')
    requested=sorted(metrics)
    standard=get_standard(standard_id)
    snapshot=repo.assessment_inputs(component_id,as_of=as_of)
    component,asset=snapshot['component'],snapshot['asset']
    applicability=_object(component['applicability_json']).copy()
    applicability.update({'road_class':component['road_class'],'pavement_type':component['pavement_type'],
        'asset_type':asset['asset_type'],'component_type':component['component_type']})
    missing=[]
    status='insufficient_data'
    selected=[]
    rows=[]
    results={metric:{'status':'insufficient_data'} for metric in requested}
    not_applicable = (asset['asset_type'] != 'road' or component['component_type'] != 'pavement' or
        (_text(applicability.get('jurisdiction')) and applicability['jurisdiction'] != 'CN') or
        snapshot['as_of'][:10] < standard['effective_date'])
    if not_applicable:
        status='not_applicable'
        missing.append('standard:outside_applicability_or_effective_date')
        results={metric:{'status':'not_applicable'} for metric in requested}
    else:
        if applicability.get('jurisdiction') != 'CN': missing.append('applicability:jurisdiction')
        if applicability.get('verified') is not True or not _text(applicability.get('reference')):
            missing.append('applicability:verification_reference')
        if component['road_class'] not in ROAD_CLASSES: missing.append('applicability:road_class')
        if component['pavement_type'] not in PAVEMENT_TYPES: missing.append('applicability:pavement_type')
        selected,rows,selection_errors=_select_survey(snapshot,component)
        missing.extend(selection_errors)
        if not missing:
            lookup={row['id']:row for row in selected}
            for metric in requested:
                if metric=='RQI': results[metric],errors=_rqi(rows,lookup,component)
                elif metric=='PCI': results[metric],errors=_pci(rows,lookup,component)
                else:
                    required = 'PCI,RQI,RDI,PBI,SRI_or_PWI' if metric=='PQI' and component['road_class'] in ('expressway','class_i') and component['pavement_type']=='asphalt' else (
                        'PCI,RQI,PBI,SRI_or_PWI' if metric=='PQI' and component['road_class'] in ('expressway','class_i') else (
                        'PCI,RQI' if metric=='PQI' else 'PQI,SCI,BCI,TCI'))
                    errors=[f'{metric}:unimplemented_complete_rule_requires_{required}']
                missing.extend(errors)
            complete=sum(value['status']=='complete' for value in results.values())
            status='complete' if complete==len(requested) else ('partial' if complete else 'insufficient_data')
    relevant={'iri' if metric=='RQI' else 'distress_quantity' for metric in requested if metric in ('RQI','PCI')}
    input_rows=[row for row in rows if row['metric_code'].casefold() in relevant]
    sources={row['id']:row for row in snapshot['sources']}
    inspection_lookup={row['id']:row for row in selected}
    counts=Counter(sources[inspection_lookup[row['inspection_id']]['source_id']]['kind'] for row in input_rows)
    limitations=list(standard['limitations'])
    if counts.get('simulated'): limitations.append('Synthetic inputs: complete means this calculation has complete inputs, not real-world acceptance.')
    if counts.get('ltpp'):
        limitations.append('Cross-data-source research conversion; LTPP inputs do not establish a Chinese-road formal assessment.')
        applicability['assessment_basis']='cross_source_research_conversion'
    snapshot.update({'standard':standard, 'algorithm_version':ALGORITHM_VERSION,
        'requested_metrics':requested, 'selected_inspection_ids':sorted(row['id'] for row in selected),
        'selection_policy':'latest eligible physical survey; one source-qualified batch/direction/lane/extent/denominator; rejected inputs excluded; no older-field fallback'})
    digest=content_hash(snapshot)
    return AssessmentResult(id='assessment:'+digest, status=status, metrics=results,
        missing_inputs=sorted(set(missing)), standard_id=standard_id, clauses=standard['clauses'],
        input_ids=sorted(row['id'] for row in input_rows), input_hash=digest,
        asset_id=asset['id'], component_id=component_id, as_of=snapshot['as_of'],
        algorithm_version=ALGORITHM_VERSION, inspection_ids=snapshot['selected_inspection_ids'],
        source_counts=dict(sorted(counts.items())), applicability=applicability,
        input_snapshot=snapshot, limitations=limitations)
