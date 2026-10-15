"""Pure physical-quantity proposals. Quotes and budgets have explicit currencies.

These are engineering-review candidates, not validated treatment-effect models.
Only complete PCI physical terms are priced; IRI/severity/confidence never become
repair quantities. Older surveys and repeated analysis of one survey are not added.
"""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
import math

from services.infra.contracts import AssessmentResult, ForecastResult, MaintenanceCandidate, canonical_json, content_hash

EFFECT_BASIS = 'Treatment benefit and risk reduction are unknown: no validated effect model.'


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f'{name} requires a finite nonnegative number')
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} requires explicit text')
    return value


def _quote(quote, *, unit, currency, pavement):
    if not isinstance(quote, dict) or set(quote) - {'action','quantity_unit','unit_price','currency','source','quoted_at','simulated','pavement_types'}:
        raise ValueError('Quote contains unsupported fields')
    _text(quote.get('action'), 'quote action')
    _text(quote.get('source'), 'quote source')
    stamp = _text(quote.get('quoted_at'), 'quote date')
    try:
        when = datetime.fromisoformat(stamp.replace('Z','+00:00'))
    except ValueError as exc:
        raise ValueError('Quote date requires ISO time with timezone') from exc
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError('Quote date requires timezone')
    _number(quote.get('unit_price'), 'unit_price')
    if quote.get('quantity_unit') != unit:
        raise ValueError('Quote quantity unit mismatch; no implicit conversion')
    if quote.get('currency', currency) != currency:
        raise ValueError('Quote currency mismatch; no implicit exchange rate')
    if type(quote.get('simulated')) is not bool:
        raise ValueError('Quote requires explicit simulated boolean')
    allowed = quote.get('pavement_types')
    if not isinstance(allowed,list) or not allowed or any(x not in ('asphalt','concrete') for x in allowed) or pavement not in allowed:
        raise ValueError('Quote requires matching explicit pavement applicability')
    return quote


def propose_maintenance(assessments: list[AssessmentResult], *, forecasts: list[ForecastResult],
                        budget: float, cost_catalog: dict) -> list[MaintenanceCandidate]:
    """One candidate per asset/component, retaining every supplied basis ID.

    Catalog: version, currency (ISO-like uppercase), quotes keyed by physical
    distress label. Each quote states action, quantity_unit, unit_price, source,
    timezone-qualified quoted_at, simulated boolean and pavement_types. Its action
    is a caller-selected treatment for engineering review, not a JTG prescription.
    budget is in catalog currency, entirely separate from legacy monthly_budget 万.
    Unknown quotes remain None and block approval; underbudget proposals retain
    their physical quantities without manufacturing a benefit estimate.
    """
    _number(budget,'budget')
    if not isinstance(assessments,list) or not isinstance(forecasts,list):
        raise ValueError('Assessment/forecast bases must be lists')
    if any(not isinstance(a,AssessmentResult) for a in assessments) or any(not isinstance(f,ForecastResult) for f in forecasts):
        raise ValueError('Typed assessment/forecast snapshots are required')
    if not isinstance(cost_catalog,dict) or set(cost_catalog) != {'version','currency','quotes'}:
        raise ValueError('Catalog requires version, currency and quotes')
    _text(cost_catalog['version'],'cost catalog version')
    currency=_text(cost_catalog['currency'],'currency')
    if len(currency)!=3 or not currency.isascii() or not currency.isupper() or not currency.isalpha():
        raise ValueError('Currency must be explicit uppercase three-letter code')
    if not isinstance(cost_catalog['quotes'],dict): raise ValueError('quotes must be an object')
    # Detach all nested data before calculations or constructing output snapshots.
    assessments,forecasts,cost_catalog=deepcopy((assessments,forecasts,cost_catalog))
    canonical_json([a.to_dict() for a in assessments]); canonical_json([f.to_dict() for f in forecasts]); canonical_json(cost_catalog)
    if len({a.id for a in assessments})!=len(assessments) or len({f.id for f in forecasts})!=len(forecasts):
        raise ValueError('Duplicate basis IDs')
    grouped=defaultdict(list)
    for assessment in assessments:
        if not assessment.asset_id or not assessment.component_id: raise ValueError('Assessment ownership is required')
        grouped[(assessment.asset_id,assessment.component_id)].append(assessment)
    results=[]
    for (asset_id,component_id),bases in sorted(grouped.items()):
        eligible=[a for a in bases if a.status in ('complete','partial') and a.metrics.get('PCI',{}).get('status')=='complete']
        if not eligible: continue
        newest=max(a.as_of for a in eligible)
        selected=sorted((a for a in eligible if a.as_of==newest),key=lambda a:a.id)
        terms={}
        for assessment in selected:
            for term in assessment.metrics['PCI'].get('terms',[]):
                ident=term['observation_id']
                if ident in terms and terms[ident]!=term: raise ValueError('Conflicting physical terms')
                terms[ident]=term
        actions=[]
        pavement=selected[0].applicability.get('pavement_type')
        for ident,term in sorted(terms.items()):
            quantity=_number(term['quantity'],'physical quantity')
            if quantity==0: continue
            unit=term['quantity_unit']
            # A PCI grid coefficient is an assessment convention, not the area
            # or length a contractor will treat. Require measurement instead.
            if unit not in ('m','m2'): continue
            label=term['label']; quote=cost_catalog['quotes'].get(label)
            action={'action':'engineering_review:'+label,'label':label,'severity':term['severity'],
                'quantity':quantity,'quantity_unit':unit,'observation_ids':[ident],
                'inspection_ids':[term['inspection_id']], 'unit_price':None,'estimated_cost':None,
                'currency':currency,'cost_basis':'awaiting_quote','quote':None,
                'applicability':'Complete physical PCI term; treatment suitability requires engineering review.',
                'effect_basis':EFFECT_BASIS}
            if quote is not None:
                _quote(quote,unit=unit,currency=currency,pavement=pavement)
                cost=quantity*quote['unit_price']; _number(cost,'estimated cost')
                action.update(action=quote['action'],unit_price=quote['unit_price'],estimated_cost=cost,
                    cost_basis='simulated_unit_price' if quote['simulated'] else 'explicit_quote',quote=deepcopy(quote))
            actions.append(action)
        if not actions: continue
        matching=sorted((f for f in forecasts if (f.asset_id,f.component_id)==(asset_id,component_id)),key=lambda f:f.id)
        bases=sorted(bases,key=lambda a:a.id)
        costs=[a['estimated_cost'] for a in actions]
        try: total=None if any(c is None for c in costs) else math.fsum(costs)
        except OverflowError as exc: raise ValueError('Nonfinite total cost') from exc
        if total is not None: _number(total,'total cost')
        budget_status='unknown_cost' if total is None else ('sufficient' if total<=budget else 'insufficient')
        provenance='simulated' if any(a.source_counts.get('simulated') for a in bases) else 'source-backed'
        assumptions=[f'Physical quantities are {provenance}; this proposal is not real-world validation.',
            'No benefit or risk reduction estimate is supported.',
            'Newest complete PCI survey only; older/duplicate measurements are not summed.',
            'Contractor suitability, scope and any costs outside quoted unit prices require review.',
            f'Budget {budget} {currency}: {budget_status}; legacy 万CNY settings are independent.']
        snapshot={'assessments':[a.to_dict() for a in bases],'forecasts':[f.to_dict() for f in matching],
                  'budget':budget,'cost_catalog':cost_catalog,'proposal_algorithm':'physical-quotes/1'}
        digest=content_hash(snapshot)
        cost_basis='awaiting_quote' if total is None else ('simulated_unit_price' if any(a['cost_basis']=='simulated_unit_price' for a in actions) else 'explicit_quote')
        results.append(MaintenanceCandidate(id='maintenance:'+digest,asset_id=asset_id,component_id=component_id,
            assessment_ids=[a.id for a in bases],forecast_ids=[f.id for f in matching],input_hash=digest,
            cost_catalog_version=cost_catalog['version'],actions=actions,cost=total,currency=currency,
            cost_basis=cost_basis,effect_basis=EFFECT_BASIS,assumptions=assumptions,
            budget=budget,budget_status=budget_status,cost_catalog=deepcopy(cost_catalog)))
    return results
