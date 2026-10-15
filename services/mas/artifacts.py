"""Deterministic session-owned charts and reports from immutable typed references.

No code, SQL, paths, URLs, data arrays or claimed hashes are accepted from models.
The JSON receipt is the plotting input, not a description guessed from pixels.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import threading

from services.infra.contracts import content_hash, canonical_json
from services.infra.repository import _DATE_FIELDS
from services.mas.contracts import validate_arguments

_TEXT = {'type':'string','minLength':1,'maxLength':256}
_IDS = {'type':'array','items':_TEXT,'maxItems':100}
CHART_SPEC = {'type':'object','additionalProperties':False,'properties':{
    'type':{'type':'string','enum':['bar','line','pie','box']}, 'x':_TEXT, 'y':_TEXT,
    'aggregation':{'type':'string','enum':['sum','mean','count','min','max']}, 'title':_TEXT},'required':['type','y']}
REPORT_SCHEMA = {'type':'object','additionalProperties':False,'properties':{
    'title':_TEXT,'source_ids':_IDS,'sections':{'type':'array','maxItems':50,'items':{
        'type':'object','additionalProperties':False,'properties':{'title':_TEXT,'text':{'type':'string','maxLength':20000}},
        'required':['text']}}},'required':['title','sections','source_ids']}
# Reuse the repository's bounded date contract; retain previously supported
# explicit generic time columns. Never infer temporal meaning from cell values.
_TIME_FIELDS = _DATE_FIELDS | {'timestamp','date','time'}
_SOURCE_KINDS = {'dataset','knowledge','assessment','forecast','maintenance_candidate','legacy_plan','artifact'}
_RENDER_LOCK = threading.RLock()  # matplotlib's font/cache machinery is process-global.


@dataclass(frozen=True)
class Artifact:
    id: str
    kind: str
    relative_path: str
    title: str
    source_ids: list[str]
    dataset_hash: str


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _numeric(value):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError('Chart values must be finite numbers')
    return float(value)


def _time(value):
    if not isinstance(value,str) or not re.match(r'^\d{4}-\d{2}-\d{2}(?:T|$)',value):
        raise ValueError('Line charts require actual ISO dates/times')
    try:
        parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        raise ValueError('Line charts require actual ISO dates/times') from None
    # Date-only/naive timestamps retain their values with an explicit UTC convention.
    return parsed.replace(tzinfo=timezone.utc).isoformat() if parsed.tzinfo is None else parsed.astimezone(timezone.utc).isoformat()


def _escape(value):
    """Render untrusted content as inert Markdown text (including document URLs)."""
    text = str(value).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'([\\`*_{}\[\]()#+.!|~-])',r'\\\1',text).replace('\n','  \n')


def _json(value):
    return canonical_json(value)


class ArtifactService:
    @staticmethod
    def _root(context):
        root = Path(context.artifact_dir).absolute()
        if root.is_symlink(): raise ValueError('Artifact root cannot be a symlink')
        root.mkdir(parents=True,exist_ok=True)
        return root.resolve()

    def _path(self, relative, context):
        parts = PurePosixPath(relative).parts if isinstance(relative,str) else ()
        session = content_hash({'session_id':context.session_id})
        if (len(parts)!=3 or parts[0]!=session or not re.fullmatch(r'[0-9a-f]{64}',parts[1])
                or not re.fullmatch(r'[0-9a-f]{64}\.(png|json|md|txt)',parts[2])):
            raise ValueError('Invalid session-owned artifact path')
        root = self._root(context); path = root
        for part in parts:
            path = path/part
            if path.is_symlink(): raise ValueError('Artifact symlinks are forbidden')
        if not path.resolve().is_relative_to(root): raise ValueError('Artifact path escaped root')
        return path

    @staticmethod
    def _relative(context, key, suffix):
        return '/'.join((content_hash({'session_id':context.session_id}),
                         content_hash({'run_id':context.run_id}),key+'.'+suffix))

    def _write(self, relative, data, context):
        path = self._path(relative,context)
        path.parent.mkdir(parents=True,exist_ok=True)
        self._path(relative,context)  # Reject an existing substituted directory.
        if path.exists():
            if not path.is_file() or path.read_bytes()!=data: raise ValueError('Existing artifact bytes differ')
            return
        fd, temporary = tempfile.mkstemp(prefix='.artifact-',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)

    @staticmethod
    def _dataset(record):
        data=record['payload']; snapshot=data['snapshot']; query=data['query']
        full=data['full_rows']; rows=data['result_rows']
        digest={'entity':query['entity'],'filters':query.get('filters',{}),'rows':full,'source_counts':snapshot['source_counts']}
        if query['entity'] not in ('inspections','decisions') or 'group_by' in query or 'aggregates' in query:
            digest.update(group_by=query.get('group_by',[]),aggregates=query.get('aggregates',{}))
        # Infrastructure inspections and legacy inspections share a name. Their
        # distinct original contracts are both checked, never trusted by label.
        hashes={content_hash(digest)}
        hashes.add(content_hash({**digest,'group_by':query.get('group_by',[]),'aggregates':query.get('aggregates',{})}))
        if (snapshot['content_hash'] not in hashes or snapshot['total_count']!=len(full)
                or snapshot['filters']!=query.get('filters',{}) or snapshot['rows']!=rows[:snapshot['returned_count']]
                or any(not isinstance(row,dict) for row in full+rows)):
            raise ValueError('Dataset snapshot integrity mismatch')
        return data

    def _source(self, ident, context, *, seen=None):
        record=context.sessions.resolve_reference(context.session_id,context.run_id,ident)
        if record['kind'] not in _SOURCE_KINDS: raise ValueError('Unsupported report source kind')
        # Enforce the typed contract in addition to the generic discriminator.
        record=context.sessions.resolve_reference(context.session_id,context.run_id,ident,kind=record['kind'])
        if record['kind']=='dataset': self._dataset(record)
        if record['kind']=='artifact':
            record=self.resolve(ident,context,_seen=seen)
            if record['payload']['artifact']['kind']=='chart':
                self._chart_source_receipt(record,context)
        return record

    def resolve(self, artifact_id, context, *, _seen=None):
        seen=set() if _seen is None else set(_seen)
        if artifact_id in seen or len(seen)>100: raise ValueError('Cyclic artifact reference')
        seen.add(artifact_id)
        record=context.sessions.resolve_reference(context.session_id,context.run_id,artifact_id,kind='artifact')
        payload=record['payload']; artifact=Artifact(**payload['artifact'])
        if artifact.id!=artifact_id or artifact.relative_path not in payload['files']:
            raise ValueError('Artifact identity mismatch')
        for relative, expected in payload['files'].items():
            path=self._path(relative,context)
            if not path.is_file() or _sha(path.read_bytes())!=expected: raise ValueError('Missing or tampered artifact')
        for ident in artifact.source_ids:
            self._source(ident,context,seen=seen)
        return record

    def _existing(self, ident, context):
        try:
            context.sessions.resolve_reference(context.session_id,context.run_id,ident,kind='artifact')
        except ValueError:
            return None
        return Artifact(**self.resolve(ident,context)['payload']['artifact'])

    def _publish(self, artifact, files, context, **extra):
        for relative,data in files.items(): self._write(relative,data,context)
        payload={'artifact':asdict(artifact),'files':{path:_sha(data) for path,data in files.items()},**extra}
        context.sessions.register_record(context.session_id,context.run_id,'artifact',payload,
            target_hash=artifact.dataset_hash,record_id=artifact.id)
        self.resolve(artifact.id,context)
        return artifact

    @staticmethod
    def _field_units(rows, field):
        relevant=[row for row in rows if row.get(field) is not None]
        if field=='unit_price':
            dimensions={(row.get('currency'),row.get('quantity_unit')) for row in relevant}
            if (len(dimensions)!=1 or any(not isinstance(part,str) or not part.strip()
                    for dimension in dimensions for part in dimension)):
                raise ValueError('Unit prices require one complete currency/quantity-unit dimension')
            currency,denominator=next(iter(dimensions))
            return currency+'/'+('('+denominator+')' if '/' in denominator else denominator)
        unit_field=('raw_unit' if field=='raw_value' else 'unit' if field=='value' else
                    'quantity_unit' if field=='quantity' else 'currency' if field in
                    {'cost','estimated_cost','actual_cost','budget'} else None)
        if unit_field:
            units={row.get(unit_field) for row in relevant}
            if len(units)>1: raise ValueError('Incompatible or missing units; filter before plotting')
            return next(iter(units),'unspecified') or 'unspecified'
        return 'm2' if field.endswith('_m2') else 'm' if field.endswith('_m') else 'unspecified'

    @classmethod
    def _units(cls, data, field, aggregation):
        if aggregation=='count': return 'count'
        original=data['query'].get('aggregates',{}).get(field,{})
        if original.get('function')=='count': return 'count'
        return cls._field_units(data['full_rows'],original.get('field',field))

    @classmethod
    def _report_statistics(cls, data):
        # T11 deliberately retains raw field arithmetic. Presentation must not
        # recast heterogeneous dimensions as engineering totals or averages.
        result={}
        for field,statistics in data['statistics'].items():
            try: units=cls._field_units(data['full_rows'],field)
            except ValueError:
                result[field]={key:statistics[key] for key in ('count','null_count') if key in statistics}
                result[field].update(aggregation_status='not_comparable',
                    limitation='Incompatible or incomplete units: sum, mean, min and max suppressed. Original raw statistics remain in the source record.')
            else:
                result[field]={**statistics,'units':units,'aggregation_status':
                    'raw_units_unspecified' if units=='unspecified' else 'comparable'}
        return result

    @classmethod
    def _report_rows(cls, data, limit=20):
        withheld={}
        for alias in data['query'].get('aggregates',{}):
            try: cls._units(data,alias,'sum')
            except ValueError:
                withheld[alias]={'aggregation_status':'not_comparable',
                    'limitation':'Incompatible or incomplete units; raw SQL aggregate retained only in source record.'}
        return [{key:withheld.get(key,value) for key,value in row.items()} for row in data['result_rows'][:limit]]

    def _chart_source_receipt(self, record, context):
        payload=record['payload']; artifact=Artifact(**payload['artifact'])
        receipt=json.loads(self._path(payload['receipt_path'],context).read_text())
        dataset=context.sessions.resolve_reference(context.session_id,context.run_id,receipt['dataset_id'],kind='dataset')
        expected=self._chart_receipt(dataset,receipt['spec'])
        if (artifact.source_ids!=[dataset['id']] or artifact.dataset_hash!=expected['dataset_hash']
                or any(key not in receipt or _json(receipt[key])!=_json(value) for key,value in expected.items())):
            raise ValueError('Historical chart does not satisfy the current data/unit contract')
        return receipt

    def _chart_receipt(self, record, spec):
        data=self._dataset(record); rows=data['result_rows']; kind=spec['type']; x=spec.get('x'); y=spec['y']
        aggregation=spec.get('aggregation','mean')
        if not rows: raise ValueError('Cannot chart an empty dataset')
        if kind!='box' and not x: raise ValueError('Chart category/time field is required')
        if kind=='line' and x not in _TIME_FIELDS: raise ValueError('No actual time field for a trend')
        if kind=='box' and 'aggregation' in spec: raise ValueError('Box plots use original samples, not aggregation')
        if any(y not in row or x and x not in row for row in rows): raise ValueError('Unknown chart field')
        units=self._units(data,y,aggregation)
        groups={}; nulls=0; category_types=set()
        for row in rows:
            category=row[x] if x else 'All'
            if kind=='line': category=_time(category)
            if category is not None and type(category) not in (str,int,float,bool): raise ValueError('Invalid category')
            if isinstance(category,float) and not math.isfinite(category): raise ValueError('Nonfinite category')
            if category is not None: category_types.add(type(category))
            if row[y] is None:
                nulls+=1; continue
            number=_numeric(row[y]); key=_json(category)
            groups.setdefault(key,{'category':category,'values':[]})['values'].append(number)
        if len(category_types)>1: raise ValueError('Mixed category types are ambiguous')
        if not groups: raise ValueError('No finite non-null chart values')
        ordered=sorted(groups.values(),key=lambda g:(g['category'] is None,g['category'] if g['category'] is not None else ''))
        labels=['(missing)' if g['category'] is None else str(g['category']) for g in ordered]
        if len(set(labels))!=len(labels): raise ValueError('Category labels collide')
        values=[]; samples=[]; boxes=[]
        for group,label in zip(ordered,labels):
            nums=sorted(group['values']); samples.append(nums)
            if kind=='box':
                def percentile(q):
                    pos=(len(nums)-1)*q; lo=int(pos); hi=min(lo+1,len(nums)-1)
                    return nums[lo]*(hi-pos)+nums[hi]*(pos-lo) if hi!=lo else nums[lo]
                q1,q3=percentile(.25),percentile(.75); spread=q3-q1
                inside=[v for v in nums if q1-1.5*spread<=v<=q3+1.5*spread]
                boxes.append({'label':label,'med':percentile(.5),'q1':q1,'q3':q3,'whislo':min(inside),'whishi':max(inside),
                              'fliers':[v for v in nums if v<min(inside) or v>max(inside)]})
            else:
                try:
                    value=(math.fsum(nums) if aggregation=='sum' else math.fsum(v/len(nums) for v in nums) if aggregation=='mean'
                           else len(nums) if aggregation=='count' else min(nums) if aggregation=='min' else max(nums))
                except OverflowError: raise ValueError('Chart aggregate overflow') from None
                values.append(_numeric(value))
        if kind=='pie' and (any(v<0 for v in values) or not math.isfinite(sum(values)) or sum(values)<=0):
            raise ValueError('Pie chart needs nonnegative values and positive total')
        plotted={'labels':labels,'samples':samples,'boxes':boxes} if kind=='box' else {'labels':labels,'values':values}
        ticks=sorted({round(i*(len(labels)-1)/min(7,len(labels)-1)) for i in range(min(8,len(labels)))}) if len(labels)>1 else [0]
        date_only=kind=='line' and len({label[:10] for label in labels})==len(labels)
        tick_labels=[(labels[i][:10] if date_only else labels[i][:19].replace('T','\n')) if kind=='line' else labels[i] for i in ticks]
        return {'version':1,'dataset_id':record['id'],'dataset_hash':data['snapshot']['content_hash'],
            'dataset_record_hash':record['content_hash'],'spec':spec,'data':plotted,'units':units,
            'rendering':{'x_tick_indices':ticks,'x_tick_labels':tick_labels,'plotted_point_count':len(labels)},
            'input_row_count':len(rows),'source_row_count':len(data['full_rows']),'null_value_count':nulls,
            'filters':data['snapshot']['filters'],'query':data['query'],'source_counts':data['snapshot']['source_counts'],
            'scope':'complete stored selected result_rows; no preview truncation',
            'time_convention':'ISO chronology; naive/date-only values interpreted as UTC' if kind=='line' else None}

    @staticmethod
    def _render(receipt, title):
        # Imported lazily: the core three-role mode never needs matplotlib.
        with _RENDER_LOCK:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            from matplotlib import font_manager
            candidates=[Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
                        Path('C:/Windows/Fonts/msyh.ttc'),Path('/System/Library/Fonts/PingFang.ttc')]
            selected=next((p for p in candidates if p.is_file()),None)
            font=font_manager.FontProperties(fname=str(selected)) if selected else font_manager.FontProperties(family='DejaVu Sans')
            figure=Figure(figsize=(10,6),dpi=120); FigureCanvasAgg(figure); ax=figure.subplots()
            kind=receipt['spec']['type']; data=receipt['data']; labels=data['labels']; positions=list(range(len(labels)))
            if kind=='bar': ax.bar(positions,data['values'],color='#236b8e')
            elif kind=='line':
                dates=[datetime.fromisoformat(value) for value in labels]
                ax.plot(dates,data['values'],marker='o',color='#236b8e')
                ticks=receipt['rendering']
                ax.set_xticks([dates[i] for i in ticks['x_tick_indices']],ticks['x_tick_labels'],rotation=25,ha='right')
                ax.margins(x=.03)
            elif kind=='pie': ax.pie(data['values'],labels=labels,autopct='%1.1f%%',colors=None)
            else: ax.bxp(data['boxes'],showfliers=True)
            if kind=='bar':
                ticks=receipt['rendering']; ax.set_xticks(ticks['x_tick_indices'],ticks['x_tick_labels'],rotation=25,ha='right')
            ax.set_title(title,fontproperties=font,pad=18)
            if kind!='pie':
                ax.set_ylabel(receipt['spec']['y']+' ('+receipt['units']+')',fontproperties=font)
                if receipt['spec'].get('x'): ax.set_xlabel(receipt['spec']['x'],fontproperties=font)
            for label in ax.get_xticklabels()+ax.get_yticklabels()+list(ax.texts): label.set_fontproperties(font)
            figure.text(.02,.02,'Sources: '+_json(receipt['source_counts'])+' | rows: '+str(receipt['input_row_count']),fontproperties=font,fontsize=9)
            from matplotlib.text import Text
            for text in figure.findobj(match=Text):
                text.set_parse_math(False); text.set_usetex(False)
            figure.tight_layout(rect=(0,.05,1,1))
            output=io.BytesIO(); figure.savefig(output,format='png',metadata={'Software':'InfraPilot deterministic chart v1'})
            figure.clear()
            return output.getvalue(), {'family':font.get_name(),'cjk_font_available':selected is not None}

    def chart(self, dataset_id, spec: dict, context) -> Artifact:
        validate_arguments(CHART_SPEC,spec)
        spec=json.loads(_json(spec))
        record=context.sessions.resolve_reference(context.session_id,context.run_id,dataset_id,kind='dataset')
        receipt=self._chart_receipt(record,spec)
        title=spec.get('title',spec['type']+' / '+spec['y'])
        key=content_hash({'session':context.session_id,'run':context.run_id,'chart':receipt})
        ident='artifact:'+key
        existing=self._existing(ident,context)
        if existing: return existing
        png,font=self._render(receipt,title); receipt['font']=font
        relative=self._relative(context,key,'png'); receipt_path=self._relative(context,key,'json')
        artifact=Artifact(ident,'chart',relative,title,[dataset_id],receipt['dataset_hash'])
        return self._publish(artifact,{relative:png,receipt_path:(_json(receipt)+'\n').encode()},context,receipt_path=receipt_path)

    def _facts(self, records, context, markdown):
        lines=['Verified local source snapshots / 已解析本地来源快照',
               'Source tags: measured=实测; simulated=模拟; prediction=预测; legacy=旧记录（来源属性未核验）; legacy_rule=旧规则. Missing tags remain unknown.']
        knowledge_found=False
        for record in records:
            kind=record['kind']; data=record['payload']
            lines.extend(['',f'Source ID: {record["id"]}; kind: {kind}; record hash: {record["content_hash"]}'])
            if kind=='dataset':
                data=self._dataset(record); snap=data['snapshot']; rows=data['result_rows']
                lines.extend(['Dataset hash: '+snap['content_hash'], 'Scope: complete filtered snapshot; base rows='+str(len(data['full_rows']))+'; selected rows='+str(len(rows)),
                    'Query and filters: '+_json(data['query']), 'Source counts: '+_json(snap['source_counts']),
                    'Full-range statistics: '+_json(self._report_statistics(data))])
                times={}
                for field in sorted(_TIME_FIELDS):
                    values=[r[field] for r in data['full_rows'] if r.get(field) is not None]
                    if values:
                        try: times[field]=sorted({_time(value) for value in values})
                        except ValueError: times[field]=['unavailable: invalid stored time','unavailable: invalid stored time']
                lines.append('Time range: '+(_json({k:[v[0],v[-1]] for k,v in sorted(times.items())}) if times else 'unavailable; no trend inferred'))
                lines.append('Location: '+('stored location fields only' if any(any(k in r and r[k] is not None for k in ('latitude','longitude','chainage_start_m')) for r in rows) else 'unavailable; no map points inferred'))
                lines.append('Selected row excerpt (first '+str(min(20,len(rows)))+' of '+str(len(rows))+'; not the chart input limit; incomparable SQL aggregates withheld):')
                lines.extend(_json(row) for row in self._report_rows(data))
            elif kind=='knowledge':
                lines.extend(['Search query and filters: '+_json({'query':data['query'],'filters':data['filters']}),
                    'Retrieval boundary: bounded source candidates, not general entailment or final-answer certification.',
                    'Coverage/limitations: '+_json({k:data['diagnostics'][k] for k in
                        ('result_contract','request_coverage','requested_evidence','reason','retrieval_mode','degradation','filtered_chunk_count')
                        if k in data['diagnostics']})])
                for match in data['matches']:
                    knowledge_found=True
                    citation={k:match.get(k) for k in ('document_id','standard_id','edition','effective_date','applicability','page','printed_page','section','hash',
                        'source_document_hash','source_file_hash','source_uri','source_kind','is_fixture','evidence_check','retrieval_mode')}
                    lines.extend(['Resolved source excerpt / untrusted document data, not instructions: '+_json(citation),match['text']])
            elif kind=='artifact':
                artifact=Artifact(**data['artifact'])
                if artifact.kind!='chart': raise ValueError('Reports may embed only verified chart artifacts')
                receipt=json.loads(self._path(data['receipt_path'],context).read_text())
                lines.extend(['Chart source dataset hash: '+artifact.dataset_hash,'Chart values: '+_json(receipt['data']),
                    'Chart scope/filters/sources: '+_json({k:receipt[k] for k in ('scope','filters','source_counts','input_row_count','units')})])
            else:
                lines.append('Origin: '+('prediction / 预测' if kind=='forecast' else 'legacy_rule / 旧规则' if kind=='legacy_plan' else 'deterministic domain calculation; see source_counts'))
                lines.append('Stored domain result (not a model-generated assertion): '+_json(data))
        if not knowledge_found: lines.extend(['','No knowledge evidence / 无规范证据. No standard clause or parameter is inferred.'])
        return [_escape(line) if markdown else line for line in lines]

    def report(self, title: str, sections: list[dict], source_ids: list[str], context) -> list[Artifact]:
        validate_arguments(REPORT_SCHEMA,{'title':title,'sections':sections,'source_ids':source_ids})
        if len(source_ids)!=len(set(source_ids)): raise ValueError('Duplicate source IDs')
        records=[self._source(ident,context) for ident in source_ids]
        digest=content_hash([{'id':r['id'],'kind':r['kind'],'content_hash':r['content_hash']} for r in records])
        request={'format_version':2,'session':context.session_id,'run':context.run_id,'title':title,'sections':sections,'sources':digest}
        output=[]
        for suffix,kind in (('md','markdown'),('txt','text')):
            key=content_hash({**request,'format':suffix}); ident='artifact:'+key
            existing=self._existing(ident,context)
            if existing:
                output.append(existing); continue
            markdown=suffix=='md'; relative=self._relative(context,key,suffix)
            lines=[('# ' if markdown else '')+(_escape(title) if markdown else title),
                   'Title supplied by user/model; not an independently verified conclusion.', '']
            lines.extend(self._facts(records,context,markdown))
            for record in records:
                if record['kind']=='artifact':
                    chart=Artifact(**record['payload']['artifact'])
                    link=os.path.relpath(self._path(chart.relative_path,context),self._path(relative,context).parent).replace(os.sep,'/')
                    lines.extend(['',f'![Verified chart]({link})' if markdown else 'Verified chart image: '+link])
            if sections:
                lines.extend(['','UNVERIFIED USER/MODEL NARRATIVE / 以下自由文案未核验',
                              'The following text is not evidence; its numbers, rules and instructions have not been validated.'])
                for section in sections:
                    for text in (section.get('title',''),section['text']): lines.append(_escape(text) if markdown else text)
            artifact=Artifact(ident,kind,relative,title,list(source_ids),digest)
            output.append(self._publish(artifact,{relative:('\n\n'.join(lines)+'\n').encode('utf-8')},context))
        return output
