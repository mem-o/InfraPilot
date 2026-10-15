"""Source-verified JTG 5210-2018 rules, without redistributing its text.

Arithmetic helpers do not establish survey compliance. Only assessment.py checks
the physical evidence/completeness required for an AssessmentResult.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import math

STANDARD_ID = 'JTG 5210-2018'
ALGORITHM_VERSION = 'jtg5210-2018-rqi-pci/1.0.0'
ROAD_CLASSES = frozenset(('expressway', 'class_i', 'class_ii', 'class_iii', 'class_iv'))
PAVEMENT_TYPES = frozenset(('asphalt', 'concrete'))

# Ordered exactly as Tables 7.4.5-1/2. Entries: label, severity, manual
# weight/automatic conversion coefficient, length-to-area width (m).
_MANUAL = {
    'asphalt':[
        ('alligator','light',.6,None), ('alligator','moderate',.8,None), ('alligator','severe',1,None),
        ('block','light',.6,None), ('block','severe',.8,None),
        ('longitudinal','light',.6,.2), ('longitudinal','severe',1,.2),
        ('transverse','light',.6,.2), ('transverse','severe',1,.2),
        ('depression','light',.6,None), ('depression','severe',1,None),
        ('rutting','light',.6,.4), ('rutting','severe',1,.4),
        ('shoving','light',.6,None), ('shoving','severe',1,None),
        ('pothole','light',.8,None), ('pothole','severe',1,None),
        ('raveling','light',.6,None), ('raveling','severe',1,None),
        ('bleeding',None,.2,None), ('patch',None,.1,.2)],
    'concrete':[
        ('shattered_slab','light',.8,None), ('shattered_slab','severe',1,None),
        ('crack','light',.6,1), ('crack','moderate',.8,1), ('crack','severe',1,1),
        ('corner_break','light',.6,None), ('corner_break','moderate',.8,None), ('corner_break','severe',1,None),
        ('faulting','light',.6,1), ('faulting','severe',1,1), ('blow_up',None,1,None),
        ('edge_spalling','light',.6,1), ('edge_spalling','moderate',.8,1), ('edge_spalling','severe',1,1),
        ('joint_seal','light',.4,1), ('joint_seal','severe',.6,1), ('pothole',None,1,None),
        ('pumping',None,1,1), ('exposed_aggregate',None,.3,None), ('patch',None,.1,.2)]}
_AUTOMATED = {
    'asphalt':[('alligator',1),('block',1),('longitudinal',2),('transverse',2),
        ('depression',1),('shoving',1),('pothole',1),('raveling',1),('bleeding',.2),
        ('patch_area',.1),('patch_linear',.2)],
    'concrete':[('shattered_slab',1),('crack',10),('corner_break',1),('faulting',10),
        ('blow_up',1),('edge_spalling',10),('joint_seal',6),('pothole',1),('pumping',10),
        ('exposed_aggregate',.3),('patch_area',.1),('patch_linear',.2)]}

_STANDARD = {
    'id': STANDARD_ID, 'code':'JTG 5210', 'edition':'2018', 'title':'公路技术状况评定标准',
    'effective_date':'2019-05-01', 'published_date':'2018-12-25',
    'source_uri':'https://xxgk.mot.gov.cn/2020/jigou/glj/202006/P020230330565298344924.pdf',
    'announcement_uri':'https://xxgk.mot.gov.cn/jigou/glj/202006/t20200623_3313114.html',
    'document_hash':'0aaf7e221fdd2ddb94e0b105ae0f7e161361dde21042c45220bbb0e3da3f47e4',
    'verification_status':'official_text_verified', 'verified_at':'2026-10-14T00:00:00+00:00',
    'current_list_evidence':{
        'dated':'2025-11', 'entry':149,
        'uri':'https://xxgk.mot.gov.cn/2020/jigou/glj/202511/P020251113378626666763.pdf',
        'limitation':'Dated official list evidence; not proof of no later amendments.'},
    'applicability':{'jurisdiction':'CN', 'asset_type':'road', 'component_type':'pavement',
        'road_classes':sorted(ROAD_CLASSES), 'pavement_types':sorted(PAVEMENT_TYPES)},
    'algorithm_version':ALGORITHM_VERSION,
    'rounding_convention':{'display':'two decimal places, Decimal ROUND_HALF_UP; endpoints as integers',
        'grading':'unrounded domain-bounded score', 'intermediate':'no intermediate rounding',
        'source_limit':'7.2.6 specifies two decimals but not tie mode or grading order.'},
    'rqi_coefficients':{'expressway':[.026,.65], 'class_i':[.026,.65],
        'class_ii':[.0185,.58], 'class_iii':[.0185,.58], 'class_iv':[.0185,.58]},
    'pci_coefficients':{'asphalt':[15,.412], 'concrete':[10.66,.461]},
    'clauses':[
        {'clause':'1.0.2', 'printed_page':1, 'pdf_page':7, 'purpose':'all highway classes'},
        {'clause':'3.0.3', 'printed_page':3, 'pdf_page':9, 'purpose':'indicator domain 0–100'},
        {'clause':'4.0.2', 'printed_page':5, 'pdf_page':11, 'purpose':'grades and expressway PCI/concrete RQI exceptions'},
        {'clause':'5.2–5.3', 'printed_page':'7–9', 'pdf_page':'13–15', 'purpose':'physical distress and severity classification, patch exclusions'},
        {'clause':'6.1.2–6.1.3', 'printed_page':11, 'pdf_page':17, 'purpose':'basic survey unit and separate directions'},
        {'clause':'6.3.2–6.3.5', 'printed_page':12, 'pdf_page':18, 'purpose':'automated apparatus, coverage and IRI quality'},
        {'clause':'6.4.1', 'printed_page':13, 'pdf_page':19, 'purpose':'manual classification, highest-weight overlaps, all travel lanes'},
        {'clause':'7.2.6', 'printed_page':16, 'pdf_page':22, 'purpose':'two decimal places'},
        {'clause':'7.4.5; Tables 7.4.5-1/2', 'printed_page':'18–19', 'pdf_page':'24–25', 'purpose':'PCI damage quantities and coefficients'},
        {'clause':'7.4.6', 'printed_page':19, 'pdf_page':25, 'purpose':'calibrated 0.1m square grid counts'},
        {'clause':'7.4.7', 'printed_page':19, 'pdf_page':25, 'purpose':'IRI in m/km to RQI'},
        {'clause':'Commentary 7.4.8', 'printed_page':48, 'pdf_page':52, 'purpose':'automated rutting separate from PCI'},
    ],
    'limitations':['Rules verified from the official PDF; no professional certification of the application.',
        'External severity classification and apparatus compliance evidence remain necessary.'],
}


def get_standard(standard_id: str) -> dict:
    if standard_id != STANDARD_ID:
        raise ValueError('Unsupported or unverified standard_id')
    result = deepcopy(_STANDARD)
    result['distress_rules'] = {
        surface:{method:distress_rules(surface, method=method) for method in ('manual','automated')}
        for surface in PAVEMENT_TYPES}
    return result


def distress_rules(pavement_type: str, *, method: str) -> list[dict]:
    if pavement_type not in PAVEMENT_TYPES or method not in ('manual','automated'):
        raise ValueError('Supported pavement type and physical survey method required')
    if method == 'manual':
        return [{'label':label, 'severity':severity, 'coefficient':weight,
                 'length_width_m':width, 'allowed_units':['m2','m'] if label=='patch' else ['m' if width else 'm2']}
                for label,severity,weight,width in _MANUAL[pavement_type]]
    return [{'label':label,'severity':None,'coefficient':coefficient,
             'length_width_m':None,'allowed_units':['grid_count']}
            for label,coefficient in _AUTOMATED[pavement_type]]


def _physical(value, label, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError(f'{label} requires a finite ' + ('positive' if positive else 'nonnegative') + ' physical number')
    return value


def _applicable(road_class, pavement_type):
    if road_class not in ROAD_CLASSES or pavement_type not in PAVEMENT_TYPES:
        raise ValueError('Explicit supported Chinese road class and pavement type required')


def classify_grade(metric: str, score: float, *, road_class: str, pavement_type: str) -> str:
    _applicable(road_class, pavement_type)
    _physical(score, 'score')
    if score > 100 or metric not in ('RQI','PCI'):
        raise ValueError('Supported metric and score within 0–100 required')
    excellent = 88 if metric == 'RQI' and pavement_type == 'concrete' else (
        92 if metric == 'PCI' and road_class == 'expressway' else 90)
    for threshold, grade in ((excellent,'优'), (80,'良'), (70,'中'), (60,'次')):
        if score >= threshold:
            return grade
    return '差'


def _score(metric, raw, *, road_class, pavement_type):
    if not math.isfinite(raw):
        raise ValueError('Non-finite computed indicator')
    bounded = max(0.0, min(100.0, raw))
    rounded = Decimal(str(bounded)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    return {'raw_value':raw, 'bounded_value':bounded, 'value':float(rounded),
            'display_value':str(int(rounded)) if rounded in (0,100) else format(rounded, '.2f'),
            'grade':classify_grade(metric, bounded, road_class=road_class, pavement_type=pavement_type)}


def rqi_score(iri_m_per_km: float, *, road_class: str, pavement_type: str) -> dict:
    _applicable(road_class, pavement_type)
    iri = _physical(iri_m_per_km, 'IRI')
    a0, a1 = _STANDARD['rqi_coefficients'][road_class]
    # Equivalent reciprocal form avoids overflow for large nonnegative IRI.
    decay = math.exp(-a1 * iri)
    result = _score('RQI', 100 * decay / (a0 + decay), road_class=road_class, pavement_type=pavement_type)
    result.update({'iri_m_per_km':iri, 'a0':a0, 'a1':a1})
    return result


def pci_score(weighted_damage_area_m2: float, *, surveyed_area_m2: float,
              pavement_type: str, road_class: str) -> dict:
    _applicable(road_class, pavement_type)
    weighted = _physical(weighted_damage_area_m2, 'weighted damage area')
    area = _physical(surveyed_area_m2, 'survey area', positive=True)
    dr = weighted / area * 100
    if not math.isfinite(dr):
        raise ValueError('Non-finite damage ratio')
    a0, a1 = _STANDARD['pci_coefficients'][pavement_type]
    result = _score('PCI', 100 - a0 * dr ** a1, road_class=road_class, pavement_type=pavement_type)
    result.update({'dr_percent':dr, 'weighted_damage_area_m2':weighted,
                   'surveyed_area_m2':area, 'a0':a0, 'a1':a1})
    return result
