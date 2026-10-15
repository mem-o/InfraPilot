"""Reproducible, read-only selection from already parsed SDR40 tables; not application code."""
import csv,json,hashlib,calendar
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date
p=Path(__file__).resolve().parent; out=p/'minimal_subset'; out.mkdir(exist_ok=True)
STATE=4; SECTION='1024'
def rows(name):
 t=json.loads((p/(name+'.json')).read_text()); assert len({len(v) for v in t.values()})==1
 return [dict(zip(t,r)) for r in zip(*t.values())]
def write(name,rr):
 (out/(name+'.jsonl')).write_text(''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rr))
 if rr:
  with (out/(name+'.csv')).open('w',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(rr[0]));w.writeheader();w.writerows(rr)
 return len(rr)
selected={}
for name in ['MON_HSS_VISIT_NO','MNT_IMP','RHB_IMP','EXPERIMENT_SECTION']:
 selected[name]=[r for r in rows(name) if r['STATE_CODE']==STATE and r['SHRP_ID']==SECTION]
visits={r['VISIT_NO']:r for r in selected['MON_HSS_VISIT_NO']}; assert len(visits)==len(selected['MON_HSS_VISIT_NO'])
for name in ['MON_HSS_RUN_NO','MON_HSS_PROFILE_SECTION']:
 selected[name]=[r for r in rows(name) if r['VISIT_NO'] in visits]
runs={(r['VISIT_NO'],r['RUN_NUMBER']):r for r in selected['MON_HSS_RUN_NO']}; assert len(runs)==len(selected['MON_HSS_RUN_NO'])
profiles={(r['VISIT_NO'],r['RUN_NUMBER']):r for r in selected['MON_HSS_PROFILE_SECTION']}; assert len(profiles)==len(selected['MON_HSS_PROFILE_SECTION'])
assert runs.keys()==profiles.keys()
counts={n:write(n,rr) for n,rr in selected.items()}
dd=[r for r in rows('INFOPAVE_LTPPDD') if r['TABLENAME'] in selected]
dd.sort(key=lambda r:(r['TABLENAME'],r['FIELD_ORDER']));write('data_dictionary',dd)
write('table_dictionary',[r for r in rows('INFOPAVE_LTPPTD') if r['TABLENAME'] in selected])
ct={r['CODETYPE'] for r in dd if r['CODETYPE']};ct.update(['MAINT_WORK','STATE_PROVINCE','PAVEMENT_FAMILY'])
codes=[r for r in rows('CODES') if r['CODETYPE'] in ct];write('codes',codes)
labels={r['CODE']:r['DETAIL'] for r in codes if r['CODETYPE']=='MAINT_WORK'}
joined=[]
for key,pr in sorted(profiles.items(),key=lambda kv:(runs[kv[0]]['START_DATE'],kv[0])):
 run=runs[key];v=visits[key[0]]
 joined.append({'STATE_CODE':STATE,'SHRP_ID':SECTION,'CONSTRUCTION_NO':v['CONSTRUCTION_NO'],'VISIT_NO':key[0],'RUN_NUMBER':key[1],
  'START_DATE':run['START_DATE'],'START_TIME':run['START_TIME'],'VISIT_DATE':v['VISIT_DATE'],'LOAD_DATE':run['LOAD_DATE'],
  'IRI_LEFT_WHEEL_PATH':pr['IRI_LEFT_WHEEL_PATH'],'IRI_RIGHT_WHEEL_PATH':pr['IRI_RIGHT_WHEEL_PATH'],'MRI':pr['MRI'],
  'IRI_UNIT':'m/km','PROFILE_RECORD_STATUS':pr['RECORD_STATUS'],'RUN_RECORD_STATUS':run['RECORD_STATUS'],'VISIT_RECORD_STATUS':v['RECORD_STATUS'],
  'SURVEY_LENGTH':run['SURVEY_LENGTH'],'AVERAGE_SPEED':run['AVERAGE_SPEED'],'IRI_CENTER_LANE':pr['IRI_CENTER_LANE'],
  'SURFACE_CONDITION':v['SURFACE_CONDITION'],'SURFACE_FINISH_TYPE':v['SURFACE_FINISH_TYPE'],
  'SOURCE_TABLE':'MON_HSS_PROFILE_SECTION','SOURCE_PK':json.dumps(list(key),separators=(',',':'))})
write('iri_per_run_joined',joined)
events=[]
for table in ['MNT_IMP','RHB_IMP']:
 for r in selected[table]:
  typ=str(r['IMP_TYPE']);events.append({'SOURCE_TABLE':table,'STATE_CODE':r['STATE_CODE'],'SHRP_ID':r['SHRP_ID'],'CONSTRUCTION_NO':r['CONSTRUCTION_NO'],
   'IMP_DATE':r['IMP_DATE'],'IMP_TYPE':typ,'IMP_TYPE_DESCRIPTION':labels.get(typ),'RECORD_STATUS':r['RECORD_STATUS'],'DATA_AVAIL_IMS':r['DATA_AVAIL_IMS'],
   'SOURCE_PK':json.dumps([r['STATE_CODE'],r['SHRP_ID'],r['IMP_DATE'],typ],separators=(',',':')),
   'DATE_PRECISION':'as_recorded_precision_not_provided','COVERAGE_COMPLETENESS':'unknown'})
events.sort(key=lambda r:(r['IMP_DATE'],r['SOURCE_TABLE'],r['IMP_TYPE']));write('maintenance_events_joined',events)
# This summary is an explicitly derived demonstration, not a source record or a national-standard assessment.
by=defaultdict(list)
for r in joined:by[r['VISIT_NO']].append(r)
summaries=[]
for vid,rr in by.items():
 valid=[r for r in rr if r['MRI'] is not None and all(r[x]=='E' for x in ['PROFILE_RECORD_STATUS','RUN_RECORD_STATUS','VISIT_RECORD_STATUS'])]
 ds=sorted({r['START_DATE'][:10] for r in valid}); assert len(ds)<=1
 if not valid:continue
 summaries.append({'STATE_CODE':STATE,'SHRP_ID':SECTION,'VISIT_NO':vid,'CONSTRUCTION_NO':rr[0]['CONSTRUCTION_NO'],'observed_at':ds[0],
  'metric':'MRI_mean_of_repeat_runs','value':sum(r['MRI'] for r in valid)/len(valid),'unit':'m/km','run_count':len(valid),
  'source_pks':json.dumps([json.loads(r['SOURCE_PK']) for r in valid],separators=(',',':')),'maintenance_history_coverage':'unknown'})
summaries.sort(key=lambda r:r['observed_at']);write('iri_per_visit_derived',summaries)
def addm(d,n):
 y=d.year+(d.month-1+n)//12;m=(d.month-1+n)%12+1
 return date(y,m,min(d.day,calendar.monthrange(y,m)[1]))
pairs=[]
for origin in summaries:
 d=date.fromisoformat(origin['observed_at']);target=addm(d,12)
 candidates=[r for r in summaries if addm(d,9)<=date.fromisoformat(r['observed_at'])<=addm(d,15)]
 if not candidates:continue
 t=min(candidates,key=lambda r:(abs((date.fromisoformat(r['observed_at'])-target).days),r['observed_at']))
 intervening=[e for e in events if origin['observed_at']<e['IMP_DATE'][:10]<=t['observed_at']]
 pairs.append({'origin_visit_no':origin['VISIT_NO'],'target_visit_no':t['VISIT_NO'],'origin_observed_at':origin['observed_at'],'target_observed_at':t['observed_at'],
  'horizon_days':(date.fromisoformat(t['observed_at'])-d).days,'origin_mri':origin['value'],'target_mri':t['value'],'known_intervening_event_count':len(intervening),
  'intervening_events':json.dumps([e['SOURCE_PK'] for e in intervening]),'maintenance_coverage':'unknown','not_training_or_test_split':True})
write('calendar_9_to_15_month_pair_examples',pairs)
summary={'state_code':STATE,'shrp_id':SECTION,'source_release':'SDR40','counts':counts,'joined_runs':len(joined),'distinct_visit_dates':len(summaries),
 'actual_date_range':[summaries[0]['observed_at'],summaries[-1]['observed_at']],'maintenance_events':len(events),'candidate_calendar_9_to_15_month_pairs':len(pairs),
 'pairs_with_known_intervention':sum(r['known_intervening_event_count']>0 for r in pairs),
 'all_run_join_status_counts':dict(Counter((r['PROFILE_RECORD_STATUS']+r['RUN_RECORD_STATUS']+r['VISIT_RECORD_STATUS']) for r in joined)),
 'parser':'access-parser==0.0.6; construct==2.10.70','limitations':['Single section is an import/integrity sample, not sufficient for new-section holdout model evaluation.',
 'No event row is not proof of no treatment; maintenance completeness is unknown.',
 'Recorded improvement dates may be approximate; date precision is not present in selected source fields.',
 'CSV blank represents null; JSONL is canonical for preserving null versus zero.',
 'MDB stores float values with binary representation tails; source dictionary declares IRI NUMBER(5,3); raw values remain unchanged.',
 'Current-release data and later LOAD_DATE values do not establish real-time historical availability.',
 'US pavement section does not establish Chinese road class or compliance with JTG survey requirements.']}
(out/'subset_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
print(json.dumps(summary,ensure_ascii=False,indent=2));print('EVENTS',json.dumps(events,ensure_ascii=False,indent=2));print('FIRST_RUNS',json.dumps(joined[:2],ensure_ascii=False,indent=2));print('PAIRS',json.dumps(pairs,ensure_ascii=False,indent=2))
