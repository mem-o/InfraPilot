"""Local, provenance-preserving knowledge retrieval; no business DB or network I/O.

The index is rebuildable. Its SQLite transaction points to immutable, hash-checked
vector files. Synthetic backend tests exercise plumbing, not semantic accuracy.
"""
from collections import Counter
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from uuid import uuid4

from services.infra.contracts import canonical_json, content_hash
from tools.prepare_mas_models import PINNED_MODELS, verify_ready

CHUNKER_VERSION = 'page-character-offset-dual-tokenizer-v1'
SHA256 = re.compile(r'^[0-9a-f]{64}$')
APPLICABILITY_FIELDS = {'jurisdiction', 'asset_type', 'component_type'}
# Frozen development policy, not a claim that logits are probabilities.
MIN_RERANK_LOGIT = 0.0
MIN_DENSE_WITHOUT_LEXICAL = 0.75
MIN_LEXICAL_COVERAGE = 0.18


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _normal(vector):
    values = [float(v) for v in vector]
    length = math.sqrt(sum(value * value for value in values))
    if not values or not math.isfinite(length) or length <= 0:
        raise ValueError('Embedding must contain finite nonzero vectors')
    return [value / length for value in values]


def lexical_terms(text):
    """Chinese bigrams plus Latin words/numbers; never whitespace-only Chinese."""
    terms = []
    for part in re.findall(r'[\u3400-\u9fff]+|[A-Za-z][A-Za-z0-9_]*|\d+(?:\.\d+)*', text.lower()):
        if re.fullmatch(r'[\u3400-\u9fff]+', part):
            terms.extend(part[i:i+2] for i in range(len(part)-1))
            if len(part) == 1:
                terms.append(part)
        else:
            terms.append(part)
    return terms


def reciprocal_rank_fusion(first, second, k=60):
    result = {}
    for ranking in (first, second):
        for rank, ident in enumerate(ranking, 1):
            result[ident] = result.get(ident, 0.0) + 1 / (k + rank)
    return result


# Requested properties are separate from topic similarity. These small, explicit
# synonym groups are conservative retrieval constraints, not an answer model.
# Unrecognized explicit "...的<property>是多少/是什么" targets require literal
# property support instead of being silently reduced to their broad subject.
_EVIDENCE_PROPERTIES = (
    ('calibration', ('校准', '标定', '校验'), ('校准', '标定', '校验'), False),
    ('measurement_tolerance', ('误差', '精度', '容差', '公差', '偏差', '不确定度'),
     ('误差', '精度', '容差', '公差', '偏差', '不确定度'), True),
    ('sampling_rate', ('采样率', '采样频率', '采集频率'), ('采样率', '采样频率', '采集频率'), True),
    ('resolution', ('分辨率', '分辨能力'), ('分辨率', '分辨能力'), True),
    ('retention', ('保存年限', '保存期限', '保存时间', '留存年限', '保留期限'),
     ('保存', '留存', '保留'), True),
    ('service_life', ('使用寿命', '服役寿命', '使用年限'), ('寿命', '使用年限', '使用期限'), True),
    ('interval', ('多久', '多长时间', '间隔', '周期', '频次'), ('每', '间隔', '周期', '频次'), True),
    ('temperature', ('温度', '气温'), ('温度', '气温', '℃', '°C'), True),
    ('pressure', ('压力', '压强'), ('压力', '压强', 'Pa'), True),
    ('acceleration', ('加速度',), ('加速度', 'm/s²', 'm/s^2'), True),
    ('speed', ('速度', '车速'), ('速度', '车速', 'km/h'), True),
    ('power', ('功率',), ('功率', '瓦特'), True),
    ('thickness', ('厚度',), ('厚度',), True),
    ('length', ('长度',), ('长度', '长为', '长'), True),
    ('width', ('宽度',), ('宽度', '宽为', '宽'), True),
    ('area', ('面积',), ('面积', 'm²', 'm2'), True),
    ('weight', ('权重',), ('权重',), True),
    ('load', ('荷载', '载重'), ('荷载', '载重'), True),
    ('voltage', ('电压',), ('电压', '伏特'), True),
    ('coefficient', ('系数', '参数'), ('系数', '参数', 'a0', 'a1', 'a₀', 'a₁'), True),
    ('value_range', ('数值范围', '取值范围', '值域', '范围'), ('范围', '值域', '≤', '≥', '~', '～'), True),
    ('decimal_places', ('小数', '有效数字'), ('小数', '有效数字'), True),
    ('formula', ('公式', '函数关系'), ('公式', '函数', '=', '＝'), False),
    ('retirement', ('报废', '退役', '淘汰'), ('报废', '退役', '淘汰'), False),
    ('shutdown', ('停用', '停机', '停止使用'), ('停用', '停机', '停止使用'), False),
    ('interpolation', ('插值', '内插', '外推'), ('插值', '内插', '外推'), False),
    ('imputation', ('补录', '补填', '填补'), ('补录', '补填', '填补'), False),
    ('retest', ('复测', '重测', '重新检测'), ('复测', '重测', '重新检测'), False),
    ('approval', ('批准', '审批', '审批人'), ('批准', '审批', '批准人'), False),
    ('qualification', ('资质', '资格', '持证'), ('资质', '资格', '持证'), False),
    ('liability', ('责任', '负责', '由谁'), ('责任', '负责', '承担'), False),
    ('penalty', ('罚款', '处罚', '处分'), ('罚款', '处罚', '处分'), False),
    ('rounding_mode', ('四舍五入', '舍入方式', '舍入模式', '中间舍入'),
     ('四舍五入', '舍入方式', '舍入模式', '中间舍入'), False),
)
_NUMERIC_REQUEST = re.compile(r'多少|多大|多高|多低|多长|多久|几[位年月天日次个]|上限|下限|最大|最小|最高|最低')
_VALUE = re.compile(r'\d+(?:\.\d+)?|[零一二三四五六七八九十百千万两]+(?:位|年|月|天|日|次|个|米|毫米|厘米|公里|秒)')
_RULE = re.compile(r'应|须|必须|不得|禁止|允许|可以|不可|不应|不宜|可|要求|规定|按照|采用|进行|负责|承担')


# The request contract recognizes a small set of source-witness forms. Unknown
# operation tails remain literal requirements; they never disappear behind a
# recognized background property. These are structural operators, not Q/A rules.
def _operation_target(text):
    text = re.sub(r'^(?:允许|需要|应当|应该|必须|可以|能|用|采用|进行|直接|再)+', '', text)
    return re.sub(r'[\s，,。；;？！?]|[吗么呢]$', '', text)


def _request_clauses(query):
    """Split coordinated requests only when both sides have a question predicate.

    Property/category lists sharing one predicate stay together. This boundary is
    shared by property and operation extraction, so neither consumes its sibling.
    """
    predicate = re.compile(r'如何|怎样|怎么|能否|是否|可否|是多少|是什么|有多少|为多少|多长|多大|多久')
    for clause in re.split(r'[，,；;。？！?]', query):
        start = 0
        for boundary in re.finditer(r'[、和与及]', clause):
            if (predicate.search(clause[start:boundary.start()]) and
                    predicate.search(clause[boundary.end():])):
                yield clause[start:boundary.start()]
                start = boundary.end()
        yield clause[start:]


def operation_requests(query):
    result = []
    for clause in _request_clauses(query):
        match = re.search(r'(?:能否|是否|可否|如何|怎样|怎么)(.*)', clause)
        if not match:
            # Declarative modal questions also have an explicit operation tail.
            match = re.search(r'(?:还要|还需|需要|必须|可以|能|可)(.*[吗么])$', clause)
        if not match:
            continue
        target = _operation_target(match.group(1))
        kind = 'literal'
        if re.search(r'计算|换算', target):
            kind = 'calculation'
        if re.search(r'(?:避免)?重复(?:计入|计算|计量)', target):
            kind = 'single_count'
        elif re.search(r'区分|分别|分开', target):
            kind = 'partition'
        elif '同时' in target and re.search(r'计入|计算|参与|采用', target):
            kind = 'combination'
        elif target in ('处理', '处置'):
            kind = 'disposition'
        result.append({'name':'operation:'+kind, 'kind':'operation', 'operator':kind,
                       'target':target, 'query_terms':[target], 'aliases':[],
                       'requires_value':False,
                       'requires_rule':bool(re.search(r'能否|是否|可否|[吗么]$',clause))})
    return result


def _operation_witness(requirement, text):
    target, operator = requirement['target'], requirement['operator']
    if not target:
        return []
    clauses = re.split(r'[。；;\n]', text)
    if operator == 'literal':
        return [clause for clause in clauses if target in _operation_target(clause) and
                (not requirement['requires_rule'] or _RULE.search(clause))]
    if operator == 'calculation':
        # A formula or dimensional conversion is a witness; a general instruction
        # mentioning "calculation" without a relation is not.
        identifiers = re.findall(r'[A-Za-z][A-Za-z0-9_]*', target)
        nouns = re.sub(r'[A-Za-z][A-Za-z0-9_]*|计算|换算|出来|得到|由|从|按|为|成|的', '', target)
        witnesses = [clause for clause in clauses if re.search(r'=|＝|×|乘以|/|÷', clause)]
        return [clause for clause in witnesses if all(ident.lower() in text.lower() for ident in identifiers)
                and (not nouns or nouns in text)]
    if operator == 'single_count':
        return [clause for clause in clauses if re.search(r'同一|同处|重复', clause) and
                re.search(r'最大|取一|不重复|只计|单独', clause)]
    if operator == 'partition':
        normalized = text.replace('上下行', '上行下行')
        directions = [word for word in ('上行','下行') if word in target]
        return [clause for clause in clauses if re.search(r'分别|分开|不分|区分', clause) and
                all(word in normalized for word in directions)] if directions else []
    if operator == 'combination':
        return [clause for clause in clauses if re.search(r'二者取一|不参与|不同时|同时|合并', clause)]
    if operator == 'disposition':
        return [clause for clause in clauses if re.search(r'应|须|按|作为|为|作', clause) and
                re.search(r'处理|处置|无效|作废|单独评定|不参与', clause)]
    return []


def _without_reference_numbers(text):
    text = re.sub(r'(?:表|式|第)\s*\d+(?:[.\-]\d+)*(?:条|款|项)?', '', text)
    text = re.sub(r'类型\s*\d+', '类型', text)
    text = re.sub(r'^\s*\d+(?:\.\d+)*[、.)）]?\s+', '', text)
    # Digits in a0/a1, model identifiers or unit exponents are not quantities.
    return re.sub(r'(?<=[A-Za-z_])\d+', '', text)


def _numeric_witness(requirement, clause):
    cleaned = _without_reference_numbers(clause)
    if requirement['name'] == 'acceleration':
        return bool(re.search(r'\d+(?:\.\d+)?\s*(?:m/s(?:²|\^2)|米/秒(?:²|\^2))', cleaned))
    if requirement['name'] == 'speed':
        cleaned = cleaned.replace('加速度','')
        return bool(re.search(r'\d+(?:\.\d+)?\s*(?:km/h|m/s(?!²|\^)|千米/小时|米/秒(?!²|\^))', cleaned))
    if requirement['name'] == 'decimal_places':
        return bool(re.search(r'(?:\d+|[一二三四五六七八九十两]+)位(?:小数|有效数字)',cleaned))
    if requirement['name'] in ('length', 'width', 'thickness'):
        # A quantity can precede a physical-property head in a short noun phrase.
        # A real length unit and a local modifier are required: reference/model
        # numbers, incompatible dimensions and intervening clauses are not values.
        for alias in requirement['aliases']:
            pattern = (r'(?<![A-Za-z0-9_.])\d+(?:\.\d+)?\s*'
                       r'(?:毫米|厘米|公里|米|mm|cm|km|m)(?![A-Za-z0-9²³^/])\s*'
                       r'(?P<modifier>[\u3400-\u9fff]{0,6}?)'+re.escape(alias))
            for match in re.finditer(pattern, clause):
                if not re.search(r'[的为是在由按以与和或应须而且但却并]', match['modifier']):
                    return True
    # Source aliases containing variable digits are matched against raw text;
    # candidate values inside those identifiers are excluded independently.
    starts = [match.end() for alias in requirement['aliases'] for match in
              re.finditer(re.escape(alias),clause,re.I)]
    if not starts:
        return False
    for match in _VALUE.finditer(clause):
        if match.start() < min(starts):
            continue
        if match.start() and re.match(r'[A-Za-z_]',clause[match.start()-1]):
            continue
        if re.search(r'(?:表|式|类型|第)\s*$',clause[:match.start()]):
            continue
        if match.group(0) in cleaned:
            return True
    return False


def requested_evidence(query):
    """Extract auditable requested attributes; never derive them from score ranks."""
    requirements = {}
    numeric_clauses = []
    for clause in _request_clauses(query):
        for name, triggers, aliases, numeric in _EVIDENCE_PROPERTIES:
            searchable = clause.replace('加速度','') if name == 'speed' else clause
            hits = [term for term in triggers if term.lower() in searchable.lower()]
            if hits:
                old = requirements.get(name, {})
                requirements[name] = {'name':name, 'query_terms':hits, 'aliases':list(aliases),
                    'requires_value':bool(old.get('requires_value') or numeric and any(
                        _NUMERIC_REQUEST.search(part) and any(term.lower() in part.lower() for term in hits)
                        for part in clause.split('、'))),
                    'requires_rule':bool(old.get('requires_rule') or not numeric and
                        re.search(r'是否|能否|可否|可以|必须|应当|需要|由谁', clause))}
        if _NUMERIC_REQUEST.search(clause):
            numeric_clauses.append(clause)
        if '多长' in clause and '多长时间' not in clause:
            requirements['length'] = {'name':'length','query_terms':['多长'],'aliases':['长度','长'],
                                      'requires_value':True,'requires_rule':False}
        if '多大' in clause:
            requirements['dimensions'] = {'name':'dimensions','query_terms':['多大'],
                'aliases':['大小','尺寸','网格'],'requires_value':True,'requires_rule':False}
        if _NUMERIC_REQUEST.search(clause) and re.search(r'评为|算|达到',clause):
            grades = re.findall(r'(?:优|良|中|次|差)',clause)
            if grades:
                requirements['grade_threshold'] = {'name':'grade_threshold','query_terms':grades,
                    'aliases':grades,'requires_value':True,'requires_rule':False}
        focuses = re.findall(r'的([^的，,；;。？！?]{2,20}?)(?:是(?:多少|什么|哪[个些种])|有多少|为多少)', clause)
        if not focuses and not re.search(r'如何|怎样|怎么|为什么|是否|能否', clause):
            focuses = re.findall(r'^(.{2,48}?)(?:是多少|是什么|为多少)', clause)
        focuses = [part for target in focuses for part in re.split(r'和|与|及|、', target) if part]
        for target in focuses:
            focus = re.sub(r'^(?:请问|具体|最大|最小|最高|最低|允许|容许|规定|推荐|通常|一般)+', '', target)
            if not focus:
                continue
            if focus in ('轻度','中度','重度','轻','中','重'):
                continue  # A conjunctive degree modifies the shared property head.
            head = re.sub(r'(?:分别|各|具体|上限|下限|最大值|最小值|值|又|也|还|则)+$', '', focus)
            known = any(any(head.lower().endswith(term.lower()) for term in triggers)
                        for _, triggers, _, _ in _EVIDENCE_PROPERTIES)
            if not known:
                name = 'literal_property:'+focus
                requirements[name] = {'name':name, 'query_terms':[focus], 'aliases':[focus],
                                      'requires_value':bool(_NUMERIC_REQUEST.search(clause)), 'requires_rule':False}
    for clause in numeric_clauses:
        if not any(item['requires_value'] and any(term in clause for term in item['query_terms'])
                   for item in requirements.values()):
            name = 'uncovered_numeric_request:'+clause
            requirements[name] = {'name':name,'kind':'uncovered','query_terms':[clause],
                'aliases':[],'requires_value':True,'requires_rule':False}
    # Degree selectors retain their relation to the shared requested property.
    # Recognized property heads own their spans before a suffix-based fallback
    # can classify a phrase ending in 度 as a severity/category modifier.
    property_spans = [match.span() for _, triggers, _, _ in _EVIDENCE_PROPERTIES
                      for trigger in triggers for match in re.finditer(re.escape(trigger), query, re.I)]
    for match in re.finditer(r'(?:的|[、，和与])([^的、，和与\s]{1,5}度)(?=[、，和与]|权重|程度|等级)', query):
        if any(start < match.end(1) and end > match.start(1) for start, end in property_spans):
            continue
        selector = match.group(1)
        canonical = {'轻度':'轻','中度':'中','重度':'重'}.get(selector)
        requirements['category:'+selector] = {'name':'category:'+selector,'kind':'category',
            'category':canonical or selector, 'query_terms':[selector], 'aliases':[canonical or selector],
            'requires_value':False,'requires_rule':False}
    return list(requirements.values()) + operation_requests(query)


def dimensional_width_witnesses(text):
    """Area = length × a length-valued factor supplies a width, not a unitless coefficient."""
    if not re.search(r'面积|(?:单位|计量)[^。；\n]{0,24}m[²2]', text):
        return []
    return [match.group(0) for match in re.finditer(
        r'长度(?:\s*[（(][^）)]{1,8}[）)])?\s*(?:×|\*|乘以)\s*'
        r'\d+(?:\.\d+)?\s*(?:毫米|厘米|公里|米|mm|cm|km|m)(?![A-Za-z0-9²³])', text)]


def missing_evidence(requirements, text):
    """A different number in a different clause is not the requested parameter."""
    clauses = re.split(r'[，,。；;\n]', text)
    missing = []
    for requirement in requirements:
        if requirement.get('kind') == 'uncovered':
            missing.append({'property':requirement['name'],'reason':'uncovered_request'})
            continue
        if requirement.get('kind') == 'operation':
            if not _operation_witness(requirement, text):
                missing.append({'property':requirement['name'], 'target':requirement['target'],
                                'reason':'requested_operation_not_supported'})
            continue
        if requirement.get('kind') == 'category':
            normalized = text.replace('轻度','轻').replace('中度','中').replace('重度','重')
            category = re.escape(requirement['category'])
            if not re.search(r'(?:^|[\s，,、；;：:])'+category+r'(?:$|[\s，,、；;。：:])', normalized):
                missing.append({'property':requirement['name'],'reason':'category_not_stated'})
            continue
        if requirement['name'] == 'width' and dimensional_width_witnesses(text):
            continue
        matching = [clause for clause in clauses if any(alias.lower() in
                    (clause.replace('加速度','') if requirement['name']=='speed' else clause).lower()
                    for alias in requirement['aliases'])]
        # An explicit labelled table field can carry comma/semicolon-separated rows.
        for alias in requirement['aliases']:
            matching.extend(match.group(0) for match in re.finditer(
                re.escape(alias)+r'[:：][^。\n]+',text,re.I))
        if not matching:
            missing.append({'property':requirement['name'], 'reason':'property_not_stated'})
        elif requirement['requires_value'] and not any(_numeric_witness(requirement,clause) for clause in matching):
            missing.append({'property':requirement['name'], 'reason':'requested_value_not_stated'})
        elif requirement['requires_rule'] and not any(_RULE.search(clause) for clause in matching):
            missing.append({'property':requirement['name'], 'reason':'requested_rule_not_stated'})
    return missing


def source_witnesses(requirements, text):
    """Expose exact source strings used by the bounded checks, never generated answers."""
    result = []
    clauses = re.split(r'[，,。；;\n]',text)
    for requirement in requirements:
        if requirement.get('kind') == 'operation':
            witnesses = _operation_witness(requirement,text)
        elif requirement['name'] == 'width' and dimensional_width_witnesses(text):
            witnesses = dimensional_width_witnesses(text)
        elif requirement.get('kind') == 'category':
            witnesses = [clause for clause in clauses if requirement['category'] in clause]
        else:
            witnesses = [clause for clause in clauses if any(alias.lower() in clause.lower()
                         for alias in requirement['aliases']) and (not requirement['requires_value'] or
                         _numeric_witness(requirement,clause))]
            for alias in requirement['aliases']:
                witnesses.extend(match.group(0) for match in re.finditer(re.escape(alias)+r'[:：][^。\n]+',text)
                                 if not requirement['requires_value'] or _numeric_witness(requirement,match.group(0)))
        result.append({'request':requirement['name'],'source_texts':list(dict.fromkeys(witnesses))})
    return result


class ModelUnavailable(RuntimeError):
    """A local model is absent, corrupt, or could not run; degrade explicitly."""


class LocalTransformersBackend:
    """Fixed BAAI models, native Transformers only, CPU FP32 and no downloads."""
    max_query_tokens = 96
    passage_tokens = 384

    def __init__(self, model_root, *, threads=2, embedding_batch=4, reranker_batch=1):
        self.root = Path(model_root)
        self.threads = threads
        self.embedding_batch = embedding_batch
        self.reranker_batch = reranker_batch
        self._probed = False
        self._tokenizers = {}
        self._manifests = {}
        self._models = {}
        self.errors = {}

    def _probe(self):
        if self._probed:
            return
        self._probed = True
        for kind, spec in zip(('embedding', 'reranker'), PINNED_MODELS):
            directory = self.root / spec['model_id'].split('/')[-1]
            try:
                manifest = verify_ready(directory, spec)
                from transformers import AutoTokenizer
                tokenizer = AutoTokenizer.from_pretrained(str(directory), local_files_only=True,
                                                          trust_remote_code=False, use_fast=True)
                if tokenizer.model_max_length != 512:
                    raise ValueError('Pinned tokenizer must have maximum length 512')
                self._tokenizers[kind] = tokenizer
                self._manifests[kind] = manifest
            except (OSError, ValueError, ImportError, RuntimeError) as exc:
                self.errors[kind] = f'{type(exc).__name__}: {exc}'

    @property
    def embedding_signature(self):
        self._probe()
        manifest = self._manifests.get('embedding')
        return content_hash({'manifest': manifest, 'pooling': 'CLS', 'normalization': 'L2',
                             'query_instruction': '为这个句子生成表示以用于检索相关文章：'}) if manifest else None

    @property
    def reranker_signature(self):
        self._probe()
        manifest = self._manifests.get('reranker')
        return content_hash({'manifest': manifest, 'scoring': 'raw_logit'}) if manifest else None

    @property
    def chunker_signature(self):
        self._probe()
        return content_hash({'tokenizers': {kind: manifest['signature'] for kind, manifest in
                                           self._manifests.items()}, 'fallback': 'unicode-codepoints',
                             'passage_tokens': self.passage_tokens})

    def count_tokens(self, text):
        self._probe()
        # Fallback is only a lexical index until tokenizers become available.
        return max((len(tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False))
                    for tokenizer in self._tokenizers.values()), default=len(text))

    def _load_model(self, kind):
        self._probe()
        if kind not in self._manifests:
            raise ModelUnavailable(self.errors.get(kind, f'{kind} model unavailable'))
        if kind in self._models:
            return self._models[kind]
        try:
            import torch
            from transformers import AutoModel, AutoModelForSequenceClassification
            torch.set_num_threads(self.threads)
            factory = AutoModel if kind == 'embedding' else AutoModelForSequenceClassification
            name = 'bge-small-zh-v1.5' if kind == 'embedding' else 'bge-reranker-base'
            model = factory.from_pretrained(str(self.root/name), local_files_only=True,
                                            trust_remote_code=False, use_safetensors=True,
                                            dtype=torch.float32).to('cpu').eval()
            self._models[kind] = model
            return model
        except (OSError, ValueError, ImportError, RuntimeError) as exc:
            self.errors[kind] = f'{type(exc).__name__}: {exc}'
            self._manifests.pop(kind, None)
            raise ModelUnavailable(self.errors[kind]) from exc

    def _encode_batch(self, tokenizer, texts, pairs=None):
        encoded = tokenizer(texts, text_pair=pairs, padding=True, truncation=False,
                            return_tensors='pt', return_attention_mask=True, verbose=False)
        if encoded['input_ids'].shape[1] > 512:
            raise ValueError('Model token budget exceeded; no text was truncated')
        return encoded

    def embed(self, texts, *, query=False):
        model = self._load_model('embedding')
        import torch
        tokenizer = self._tokenizers['embedding']
        inputs = [('为这个句子生成表示以用于检索相关文章：' + text) if query else text for text in texts]
        result = []
        try:
            with torch.inference_mode():
                for start in range(0, len(inputs), self.embedding_batch):
                    batch = self._encode_batch(tokenizer, inputs[start:start+self.embedding_batch])
                    vectors = model(**batch).last_hidden_state[:, 0]
                    vectors = torch.nn.functional.normalize(vectors, p=2, dim=1)
                    result.extend(vectors.cpu().tolist())
        except RuntimeError as exc:
            raise ModelUnavailable(f'Embedding inference failed: {exc}') from exc
        return result

    def rerank(self, query, passages):
        model = self._load_model('reranker')
        import torch
        tokenizer = self._tokenizers['reranker']
        result = []
        try:
            with torch.inference_mode():
                for start in range(0, len(passages), self.reranker_batch):
                    texts = passages[start:start+self.reranker_batch]
                    batch = self._encode_batch(tokenizer, [query]*len(texts), texts)
                    result.extend(model(**batch).logits.reshape(-1).cpu().tolist())
        except RuntimeError as exc:
            raise ModelUnavailable(f'Rerank inference failed: {exc}') from exc
        return result


class KnowledgeService:
    def __init__(self, index_dir, *, backend=None, model_root=None):
        self.root = Path(index_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.vector_dir = self.root/'vectors'
        self.vector_dir.mkdir(exist_ok=True)
        self.backend = backend if backend is not None else LocalTransformersBackend(
            model_root or self.root/'models')
        self.last_diagnostics = {}
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.root/'knowledge.sqlite3', isolation_level=None,
                                     check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        existing = {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing - {'knowledge_meta', 'infra_standards', 'knowledge_documents', 'knowledge_chunks'}:
            self._conn.close()
            raise ValueError('Knowledge index requires a separate database')
        if existing:
            try:
                supported = ('knowledge_meta' in existing and
                    [row[0] for row in self._conn.execute('SELECT version FROM knowledge_meta')] == [1] and
                    existing == {'knowledge_meta', 'infra_standards', 'knowledge_documents', 'knowledge_chunks'})
            except sqlite3.DatabaseError:
                supported = False
            if not supported:
                self._conn.close()
                raise ValueError('Unsupported or incomplete knowledge index schema')
        self._conn.execute('PRAGMA foreign_keys=ON')
        self._conn.executescript('''
            CREATE TABLE IF NOT EXISTS knowledge_meta (version INTEGER NOT NULL);
            INSERT INTO knowledge_meta SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM knowledge_meta);
            CREATE TABLE IF NOT EXISTS infra_standards (
                id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0), code TEXT NOT NULL,
                edition TEXT NOT NULL, title TEXT NOT NULL, effective_date TEXT,
                applicability TEXT, source_uri TEXT, document_hash TEXT, verified_at TEXT,
                UNIQUE(code,edition));
            CREATE TABLE IF NOT EXISTS knowledge_documents (
                id TEXT PRIMARY KEY, standard_id TEXT NOT NULL REFERENCES infra_standards(id),
                metadata_json TEXT NOT NULL, pages_json TEXT NOT NULL, source_hash TEXT NOT NULL,
                index_signature TEXT NOT NULL, vector_file TEXT, vector_hash TEXT);
            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES knowledge_documents(id)
                ON DELETE CASCADE, ordinal INTEGER NOT NULL, payload_json TEXT NOT NULL);
        ''')
        if [row[0] for row in self._conn.execute('SELECT version FROM knowledge_meta')] != [1]:
            self._conn.close()
            raise ValueError('Unsupported knowledge index schema')

    def close(self):
        with self._lock:
            self._conn.close()

    @contextmanager
    def _transaction(self, write=False):
        self._conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield self._conn
            self._conn.execute('COMMIT')
        except BaseException:
            self._conn.execute('ROLLBACK')
            raise

    def _metadata(self, metadata):
        value = dict(metadata)
        for key in ('document_id', 'standard_id', 'code', 'edition', 'title', 'source_uri', 'source_kind'):
            if not isinstance(value.get(key), str) or not value[key].strip():
                raise ValueError(f'Missing metadata: {key}')
        if type(value.get('is_fixture')) is not bool:
            raise ValueError('is_fixture must be explicit boolean')
        if not value['is_fixture'] and not value.get('verified_at'):
            raise ValueError('Real standard text requires verified_at source review')
        if value['source_kind'] == 'official_pdf_manual_transcription':
            if not SHA256.fullmatch(str(value.get('source_document_hash', ''))):
                raise ValueError('Manual transcription requires original source_document_hash')
            if not value.get('verified_at'):
                raise ValueError('Manual transcription requires verified_at')
        applicability = value.get('applicability', {})
        if not isinstance(applicability, dict) or any(not isinstance(item, str) or not item.strip()
                for key, item in applicability.items() if key in APPLICABILITY_FIELDS):
            raise ValueError('Applicability must contain exact text values')
        canonical_json(value)
        return value

    def _read_pages(self, path, metadata, *, data):
        suffix = path.suffix.lower()
        if suffix == '.json':
            payload = json.loads(data.decode('utf-8'))
            if payload.get('schema_version') != 1 or not isinstance(payload.get('pages'), list):
                raise ValueError('Unsupported transcription schema')
            pages = payload['pages']
        elif suffix == '.pdf':
            try:
                from pypdf import PdfReader
            except ImportError as exc:
                raise ValueError('PDF support requires the optional pypdf dependency') from exc
            reader = PdfReader(io.BytesIO(data))
            pages = [{'page': number, 'section': None, 'text': page.extract_text() or ''}
                     for number, page in enumerate(reader.pages, 1)]
            empty = [page['page'] for page in pages if not page['text'].strip()]
            if empty or not pages:
                raise ValueError(f'scanned or empty PDF pages {empty}; verified transcription required')
            # Extraction is not evidence of table/formula correctness.
            if not metadata.get('extraction_verified') and not metadata['is_fixture']:
                raise ValueError('PDF extraction must be verified before use as standard evidence')
        elif suffix in ('.txt', '.md'):
            pages = [{'page': metadata.get('page'), 'section': metadata.get('section'),
                      'text': data.decode('utf-8')}]
        else:
            raise ValueError('Supported knowledge formats: .txt, .md, .pdf, controlled .json')
        if not pages:
            raise ValueError('Empty source document')
        controlled = metadata['source_kind'] == 'official_pdf_manual_transcription'
        for page in pages:
            if not isinstance(page, dict) or not isinstance(page.get('text'), str) or not page['text'].strip():
                raise ValueError('Every source page must contain nonempty text')
            if page.get('page') is not None and (type(page['page']) is not int or page['page'] < 1):
                raise ValueError('Source page must be one-based')
            if controlled:
                verification = page.get('verification', {})
                if (page.get('verified') is not True or not page.get('page') or not page.get('section') or
                        not verification.get('reviewer') or
                        verification.get('method') != 'visual_against_official_pdf' or
                        not SHA256.fullmatch(str(verification.get('page_image_sha256', '')))):
                    raise ValueError('Every manual transcription must be verified against its source page')
                if page.get('text_sha256') != _sha(page['text']):
                    raise ValueError('Transcription text hash mismatch')
                if page.get('content_kind') not in {'normative', 'formula', 'table', 'commentary'}:
                    raise ValueError('Manual transcription requires content_kind')
            if 'context_prefix' in page and not isinstance(page['context_prefix'], str):
                raise ValueError('context_prefix must be text')
        return pages

    def _signature(self, metadata, pages, source_hash):
        return content_hash({'source_hash': source_hash, 'metadata': metadata, 'pages': pages,
                             'chunker': CHUNKER_VERSION, 'tokenizers': self.backend.chunker_signature,
                             'embedding': self.backend.embedding_signature,
                             'reranker': self.backend.reranker_signature})

    def _chunks(self, metadata, pages):
        chunks = []
        for page_index, page in enumerate(pages):
            text = page['text']
            prefix = page.get('context_prefix', '')
            if self.backend.count_tokens(prefix) >= self.backend.passage_tokens:
                raise ValueError('Repeated context header exceeds passage token budget')
            if self.backend.count_tokens(prefix+text) > self.backend.passage_tokens:
                if page.get('content_kind') == 'formula' or (page.get('content_kind') == 'table' and not prefix):
                    raise ValueError('Oversize formula/table needs structured source units and context headers')
            start = 0
            while start < len(text):
                low, high = start+1, len(text)
                end = start
                while low <= high:
                    middle = (low+high)//2
                    if self.backend.count_tokens(prefix+text[start:middle]) <= self.backend.passage_tokens:
                        end, low = middle, middle+1
                    else:
                        high = middle-1
                if end == start:
                    raise ValueError('Cannot split one source character within token budget')
                if end < len(text):
                    if page.get('content_kind') == 'table':
                        boundary = text.rfind('\n', start, end)
                        if boundary < start:
                            raise ValueError('Table row exceeds token budget; provide smaller structured rows')
                        end = boundary+1
                    else:
                        # Prefer full lines/clauses while preserving contiguous coverage.
                        boundary = max(text.rfind('\n', start, end), text.rfind('。', start, end))
                        if boundary >= start + (end-start)//2:
                            end = boundary+1
                raw = text[start:end]
                payload = {key: metadata.get(key) for key in ('document_id', 'standard_id', 'code', 'edition',
                           'title', 'source_uri', 'source_kind', 'source_document_hash', 'is_fixture', 'verified_at',
                           'effective_date', 'applicability')}
                payload.update({key: page.get(key) for key in ('page', 'printed_page', 'section',
                                'content_kind', 'verification')})
                payload.update(text=prefix+raw, source_text=raw, context_prefix=prefix,
                               offset_start=start, offset_end=end, source_page_index=page_index,
                               hash=_sha(prefix+raw), source_text_hash=_sha(raw),
                               transcription_text_hash=_sha(text))
                payload['chunk_id'] = content_hash({'document': metadata['document_id'],
                    'page_index': page_index, 'offset': start, 'hash': payload['hash']})
                chunks.append(payload)
                start = end
        return chunks

    def _write_vectors(self, vectors):
        data = canonical_json(vectors).encode('utf-8')
        name = uuid4().hex+'.json'
        with tempfile.NamedTemporaryFile(dir=self.vector_dir, prefix='.vectors-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temporary, self.vector_dir/name)
        finally:
            temporary.unlink(missing_ok=True)
        return name, hashlib.sha256(data).hexdigest()

    def _index(self, metadata, pages, source_hash, *, force=False, expected_snapshot=None):
        signature = self._signature(metadata, pages, source_hash)
        previous = self._conn.execute('SELECT * FROM knowledge_documents WHERE id=?',
                                      (metadata['document_id'],)).fetchone()
        if previous and previous['index_signature'] == signature and not force:
            return {'status':'unchanged', 'document_id':metadata['document_id'], 'source_hash':source_hash}
        chunks = self._chunks(metadata, pages)
        vector_file = vector_hash = None
        degradation = None
        if self.backend.embedding_signature:
            try:
                values = self.backend.embed([chunk['text'] for chunk in chunks])
                if len(values) != len(chunks):
                    raise ValueError('Embedding count differs from chunks')
                vectors = [_normal(value) for value in values]
                if len({len(value) for value in vectors}) != 1:
                    raise ValueError('Embedding dimensions differ')
                vector_file, vector_hash = self._write_vectors(dict(zip(
                    (chunk['chunk_id'] for chunk in chunks), vectors)))
            except ModelUnavailable as exc:
                degradation = str(exc)
                signature = self._signature(metadata, pages, source_hash)
        for chunk in chunks:
            chunk['index_signature'] = signature
            chunk['source_file_hash'] = source_hash
        old_vector = None
        keep_new_vector = False
        try:
            with self._transaction(write=True) as conn:
                previous = conn.execute('SELECT * FROM knowledge_documents WHERE id=?',
                                        (metadata['document_id'],)).fetchone()
                # CAS covers text, metadata, provenance, model signature AND the
                # committed vector generation; identical source bytes are insufficient.
                if expected_snapshot is not None and (not previous or
                        content_hash(dict(previous)) != expected_snapshot):
                    receipt = {'status':'concurrent_update', 'document_id':metadata['document_id']}
                elif previous and previous['index_signature'] == signature and not force:
                    receipt = {'status':'unchanged', 'document_id':metadata['document_id'], 'source_hash':source_hash}
                else:
                    duplicate_id = None
                    provenance = {key:value for key,value in metadata.items() if key != 'document_id'}
                    # Authoritative dedupe and replacement share BEGIN IMMEDIATE.
                    for duplicate in conn.execute(
                            'SELECT id,metadata_json FROM knowledge_documents WHERE source_hash=? AND standard_id=? AND id<>?',
                            (source_hash, metadata['standard_id'], metadata['document_id'])):
                        other = json.loads(duplicate['metadata_json'])
                        if {key:value for key,value in other.items() if key != 'document_id'} == provenance:
                            duplicate_id = duplicate['id']
                            break
                    old_vector = previous['vector_file'] if previous else None
                    if duplicate_id is not None:
                        # Updating an existing stable ID to a duplicate merges it;
                        # it must not leave the superseded text in the index.
                        if previous:
                            conn.execute('DELETE FROM knowledge_documents WHERE id=?', (metadata['document_id'],))
                        receipt = {'status':'duplicate', 'document_id':duplicate_id, 'source_hash':source_hash,
                                   'replaced_document_id':metadata['document_id'] if previous else None}
                    else:
                        existing = conn.execute('SELECT * FROM infra_standards WHERE id=?',
                                                (metadata['standard_id'],)).fetchone()
                        if existing and (existing['code'], existing['edition']) != (metadata['code'], metadata['edition']):
                            raise ValueError('Standard identity cannot change its code/edition')
                        conn.execute('''INSERT INTO infra_standards
                            (id,code,edition,title,effective_date,applicability,source_uri,document_hash,verified_at)
                            VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                            title=excluded.title, effective_date=excluded.effective_date,
                            applicability=excluded.applicability, source_uri=excluded.source_uri,
                            document_hash=excluded.document_hash, verified_at=excluded.verified_at''',
                            (metadata['standard_id'], metadata['code'], metadata['edition'], metadata['title'],
                             metadata.get('effective_date'), canonical_json(metadata.get('applicability')),
                             metadata['source_uri'], metadata.get('source_document_hash', source_hash), metadata.get('verified_at')))
                        conn.execute('DELETE FROM knowledge_documents WHERE id=?',(metadata['document_id'],))
                        conn.execute('INSERT INTO knowledge_documents VALUES(?,?,?,?,?,?,?,?)',
                            (metadata['document_id'], metadata['standard_id'], canonical_json(metadata), canonical_json(pages),
                             source_hash, signature, vector_file, vector_hash))
                        conn.executemany('INSERT INTO knowledge_chunks VALUES(?,?,?,?)',
                            [(chunk['chunk_id'], metadata['document_id'], i, canonical_json(chunk))
                             for i, chunk in enumerate(chunks)])
                        keep_new_vector = True
                        receipt = {'status':'indexed', 'document_id':metadata['document_id'], 'chunks':len(chunks),
                                   'source_hash':source_hash, 'index_signature':signature,
                                   'dense_indexed':vector_file is not None, 'degradation':degradation}
        except BaseException:
            if vector_file:
                (self.vector_dir/vector_file).unlink(missing_ok=True)
            raise
        # Cleanup follows successful COMMIT, including merge and race losers.
        if vector_file and not keep_new_vector:
            (self.vector_dir/vector_file).unlink(missing_ok=True)
        if old_vector and old_vector != vector_file:
            (self.vector_dir/old_vector).unlink(missing_ok=True)
        return receipt

    def ingest(self, path: Path, *, metadata: dict) -> dict:
        with self._lock:
            source = Path(path)
            meta = self._metadata(metadata)
            data = source.read_bytes()
            pages = self._read_pages(source, meta, data=data)
            return self._index(meta, pages, hashlib.sha256(data).hexdigest())

    def document_chunks(self, document_id):
        with self._lock:
            return [json.loads(row[0]) for row in self._conn.execute(
                'SELECT payload_json FROM knowledge_chunks WHERE document_id=? ORDER BY ordinal', (document_id,))]

    def _rebuild(self):
        for row in self._conn.execute('SELECT * FROM knowledge_documents').fetchall():
            meta, pages = json.loads(row['metadata_json']), json.loads(row['pages_json'])
            corrupt = bool(self.backend.embedding_signature and not row['vector_file'])
            if row['vector_file']:
                path = self.vector_dir/row['vector_file']
                try:
                    corrupt = path.parent != self.vector_dir or path.is_symlink() or _file_sha(path) != row['vector_hash']
                except OSError:
                    corrupt = True
            if corrupt or row['index_signature'] != self._signature(meta, pages, row['source_hash']):
                self._index(meta, pages, row['source_hash'], force=corrupt, expected_snapshot=content_hash(dict(row)))

    def _snapshot(self, filters):
        rows, vectors, vector_errors = [], {}, []
        with self._transaction() as conn:
            documents = conn.execute('SELECT * FROM knowledge_documents').fetchall()
            for document in documents:
                meta = json.loads(document['metadata_json'])
                if any((meta.get('applicability', {}).get(key) if key in APPLICABILITY_FIELDS else
                        meta.get(key)) != value for key, value in filters.items()):
                    continue
                chunks = [json.loads(row[0]) for row in conn.execute(
                    'SELECT payload_json FROM knowledge_chunks WHERE document_id=? ORDER BY ordinal', (document['id'],))]
                rows.extend(chunks)
                if document['vector_file']:
                    try:
                        path = self.vector_dir/document['vector_file']
                        if path.parent != self.vector_dir or path.is_symlink() or _file_sha(path) != document['vector_hash']:
                            raise ValueError('Vector file hash mismatch')
                        stored = json.loads(path.read_text(encoding='utf-8'))
                        if set(stored) != {chunk['chunk_id'] for chunk in chunks}:
                            raise ValueError('Vector/chunk identity mismatch')
                        vectors.update({key:_normal(value) for key,value in stored.items()})
                    except (OSError, ValueError, TypeError) as exc:
                        vector_errors.append(f'{document["id"]}: {exc}')
        return rows, vectors, vector_errors

    @staticmethod
    def _bm25(query, chunks):
        terms = lexical_terms(query)
        counters = {row['chunk_id']:Counter(lexical_terms(row['text'])) for row in chunks}
        average = sum(sum(count.values()) for count in counters.values())/max(len(counters),1)
        frequencies = Counter(term for count in counters.values() for term in count)
        scores = {}
        for ident, count in counters.items():
            score = 0.0
            length = sum(count.values())
            for term in set(terms):
                frequency = count[term]
                if frequency:
                    inverse = math.log(1+(len(counters)-frequencies[term]+0.5)/(frequencies[term]+0.5))
                    score += inverse * frequency*2.5/(frequency+1.5*(0.25+0.75*length/max(average,1)))
            if score > 0:
                scores[ident] = score
        return scores

    def search(self, query: str, *, filters: dict, top_k: int=5) -> list[dict]:
        return self._search(query, filters=filters, top_k=top_k, evidence_required=True)

    def lookup_candidates(self, query: str, *, filters: dict, top_k: int=5) -> list[dict]:
        """Locate passages only; scores are not claims that a question is answerable."""
        return self._search(query, filters=filters, top_k=top_k, evidence_required=False)

    def _search(self, query, *, filters, top_k, evidence_required):
        with self._lock:
            if not isinstance(query, str) or not query.strip():
                raise ValueError('query must be nonempty text')
            if self.backend.count_tokens(query) > self.backend.max_query_tokens:
                raise ValueError('query exceeds token budget; shorten it explicitly')
            if type(top_k) is not int or not 1 <= top_k <= 5:
                raise ValueError('top_k must be between 1 and 5')
            if not isinstance(filters, dict) or set(filters)-({'document_id','standard_id','code','edition','is_fixture','source_kind'} | APPLICABILITY_FIELDS):
                raise ValueError('Unsupported knowledge filter')
            for key, value in filters.items():
                if (key == 'is_fixture' and type(value) is not bool) or (key != 'is_fixture' and
                        (not isinstance(value, str) or not value.strip())):
                    raise ValueError('Knowledge filters require exact nonempty values')
            self.last_diagnostics = {'reason':None, 'bm25':[], 'dense':[], 'rrf':[], 'rerank':[], 'degradation':[],
                'embedding_signature':self.backend.embedding_signature, 'reranker_signature':self.backend.reranker_signature,
                'abstention_policy':{'min_rerank_logit':MIN_RERANK_LOGIT, 'min_lexical_coverage':MIN_LEXICAL_COVERAGE,
                                      'min_dense_without_lexical':MIN_DENSE_WITHOUT_LEXICAL}}
            self._rebuild()
            chunks, vectors, errors = self._snapshot(filters)
            diagnostics = self.last_diagnostics
            diagnostics['degradation'].extend(errors)
            diagnostics['backend_errors'] = dict(getattr(self.backend, 'errors', {}))
            diagnostics['filtered_chunk_count'] = len(chunks)
            diagnostics['index_signatures'] = sorted({row['index_signature'] for row in chunks})
            diagnostics['top5'] = []
            if not chunks:
                diagnostics['reason'] = 'no_documents_match_filters'
                return []
            # Explicit standard-edition mentions narrow the already-filtered scope.
            # Bare years do not imply a standard version.
            references = re.findall(r'((?:JTG\s*[A-Z]?\s*\d+)|(?:[A-Z][A-Z0-9_]+))\s*[-－–—]\s*(\d{4})', query, re.I)
            if references:
                normalize_code = lambda value: re.sub(r'\s+', '', value).upper()
                requested = {(normalize_code(code), edition) for code, edition in references}
                chunks = [row for row in chunks if (normalize_code(row['code']),row['edition']) in requested]
                vectors = {row['chunk_id']:vectors[row['chunk_id']] for row in chunks if row['chunk_id'] in vectors}
                diagnostics['filtered_chunk_count'] = len(chunks)
                diagnostics['index_signatures'] = sorted({row['index_signature'] for row in chunks})
                if not chunks:
                    diagnostics['reason'] = 'query_version_not_available'
                    return []
            editions = {}
            for row in chunks:
                editions.setdefault(row['code'],set()).add(row['edition'])
            if any(len(versions)>1 for versions in editions.values()):
                diagnostics['reason'] = 'conflicting_editions'
                return []
            by_id = {row['chunk_id']:row for row in chunks}
            lexical = self._bm25(query, chunks)
            bm25 = sorted(lexical, key=lambda ident:(-lexical[ident],ident))[:20]
            def traced(ident, score):
                return dict({key:by_id[ident].get(key) for key in ('chunk_id','document_id','standard_id',
                    'edition','page','section','hash','index_signature')},score=score)
            diagnostics['bm25'] = [traced(ident,lexical[ident]) for ident in bm25]
            dense = {}
            if self.backend.embedding_signature and len(vectors)==len(chunks) and not errors:
                try:
                    query_vector = _normal(self.backend.embed([query],query=True)[0])
                    if any(len(vector)!=len(query_vector) for vector in vectors.values()):
                        raise ValueError('Query/document vector dimensions differ')
                    dense = {ident:sum(a*b for a,b in zip(query_vector,vector)) for ident,vector in vectors.items()}
                except (ModelUnavailable, ValueError) as exc:
                    diagnostics['degradation'].append(str(exc))
            if not dense:
                diagnostics['degradation'].append('Embedding unavailable or incomplete; BM25 only')
            semantic = sorted(dense, key=lambda ident:(-dense[ident],ident))[:20]
            diagnostics['dense'] = [traced(ident,dense[ident]) for ident in semantic]
            fused = reciprocal_rank_fusion(bm25,semantic,k=60)
            candidates = sorted(fused,key=lambda ident:(-fused[ident],ident))
            diagnostics['rrf'] = [traced(ident,fused[ident]) for ident in candidates]
            reranked = {}
            mode = 'hybrid_no_reranker' if dense else 'bm25_only'
            if dense and self.backend.reranker_signature and candidates:
                try:
                    scores = self.backend.rerank(query,[by_id[ident]['text'] for ident in candidates])
                    if len(scores)!=len(candidates) or any(not math.isfinite(score) for score in scores):
                        raise ValueError('Reranker returned invalid score vector')
                    reranked = dict(zip(candidates,scores))
                    candidates.sort(key=lambda ident:(-reranked[ident],-fused[ident],ident))
                    mode = 'hybrid_reranked'
                except (ModelUnavailable, ValueError) as exc:
                    diagnostics['degradation'].append(str(exc))
            if mode == 'hybrid_no_reranker':
                diagnostics['degradation'].append('Reranker unavailable; hybrid ranking only')
            diagnostics['rerank'] = [traced(ident,reranked[ident]) for ident in candidates if ident in reranked]
            query_terms = set(lexical_terms(query))
            requirements = requested_evidence(query)
            diagnostics['requested_evidence'] = requirements
            diagnostics['request_coverage'] = {'contract_version':2,
                'uncovered':[item['query_terms'][0] for item in requirements if item.get('kind')=='uncovered'],
                'parsed_operations':[item['target'] for item in requirements if item.get('kind')=='operation']}
            diagnostics['evidence_rejections'] = []
            diagnostics['result_contract'] = ('bounded_source_evidence' if evidence_required
                                                else 'relevance_candidates_only')
            result = []
            for ident in candidates:
                common = query_terms & set(lexical_terms(by_id[ident]['text']))
                lexical_support = len(common)>=2 and len(common)/max(len(query_terms),1)>=MIN_LEXICAL_COVERAGE
                if mode == 'hybrid_reranked':
                    supported = reranked[ident]>=MIN_RERANK_LOGIT and (lexical_support or dense.get(ident,0)>=MIN_DENSE_WITHOUT_LEXICAL)
                else:
                    # Degraded retrieval is deliberately more dependent on literal evidence.
                    supported = lexical_support
                if evidence_required and not supported:
                    continue
                missing = missing_evidence(requirements, by_id[ident]['text']) if evidence_required else []
                if missing:
                    diagnostics['evidence_rejections'].append({'chunk_id':ident, 'missing':missing})
                    continue
                result.append(dict(by_id[ident],score=reranked.get(ident,fused[ident]),
                                   evidence_check={'status':('candidate_only' if not evidence_required else
                                                   'requested_properties_present' if requirements else
                                                   'general_relevance_only'),
                                                   'properties':[item['name'] for item in requirements],
                                                   'source_witnesses':source_witnesses(requirements,by_id[ident]['text'])
                                                       if evidence_required else [],
                                                   'dimensional_width_witnesses':dimensional_width_witnesses(by_id[ident]['text'])
                                                       if any(item['name']=='width' for item in requirements) else []},
                                   retrieval_mode=mode,bm25_score=lexical.get(ident,0),
                                   dense_score=dense.get(ident),rrf_score=fused[ident],rerank_score=reranked.get(ident)))
                if len(result)>=top_k:
                    break
            diagnostics['reason'] = ('ok' if result else 'missing_requested_evidence'
                if diagnostics['evidence_rejections'] else 'insufficient_evidence')
            diagnostics['retrieval_mode'] = mode
            diagnostics['top5'] = [row['chunk_id'] for row in result]
            return result
