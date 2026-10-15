"""Synthetic, disposable physical survey for T5; never real-world evidence."""
from services.infra.contracts import ImportBatch, canonical_json
from services.infra.assessment import assess_condition
from services.infra.prediction import fit_model, predict_condition

AS_OF = '2025-12-31T00:00:00+00:00'
MANUAL = [('alligator','light'),('alligator','moderate'),('alligator','severe'),
 ('block','light'),('block','severe'),('longitudinal','light'),('longitudinal','severe'),
 ('transverse','light'),('transverse','severe'),('depression','light'),('depression','severe'),
 ('rutting','light'),('rutting','severe'),('shoving','light'),('shoving','severe'),
 ('pothole','light'),('pothole','severe'),('raveling','light'),('raveling','severe'),
 ('bleeding',None),('patch',None)]


def load_physical(repo):
    meta = {'scope_verified':True,'scope_ref':'synthetic:scope','survey_width_m':1,
      'iri':{'complete':True,'aggregation':'unit_mean','profile_device':True,
        'main_travel_lane':True,'valid_operating_range':True,'sample_interval_m':10,
        'measurement_ref':'synthetic:calibration','equipment_compliance_ref':'synthetic:acceptance'},
      'pci':{'complete':True,'classification_verified':True,'classification_ref':'synthetic:chapter5',
        'measurement_ref':'synthetic:physical','overlap_policy':'highest_weight_resolved',
        'overlap_ref':'synthetic:nonoverlap','all_travel_lanes':True,'acceptance_ref':'synthetic:acceptance'}}
    inspections, observations = [], []
    for year in (2024,2025):
        ident = 'i'+str(year)
        stamp = f'{year}-01-01T00:00:00+00:00'
        inspections.append({'id':ident,'asset_id':'r','component_id':'c','source_record_id':ident,
          'survey_batch_id':ident,'direction':'up','lane':'L1','chainage_start_m':0,'chainage_end_m':1000,
          'surveyed_length_m':1000,'surveyed_area_m2':1000,'observed_at':stamp,'recorded_at':stamp,
          'method':'manual','survey_metadata_json':meta})
        observations.append({'id':ident+'-iri','inspection_id':ident,'metric_code':'iri','value':2,
          'unit':'m/km','quality_flag':'valid','calibration_ref':'synthetic:profile'})
        for n,(label,severity) in enumerate(MANUAL):
            value = 12 if (label,severity)==('longitudinal','light') else (3 if (label,severity)==('pothole','light') else 0)
            observations.append({'id':f'{ident}-d{n:02}','inspection_id':ident,'metric_code':'distress_quantity',
              'standard_label':label,'raw_label':label,'severity_class':severity,'value':value,
              'unit':'m' if label in ('longitudinal','transverse','rutting') else 'm2',
              'quality_flag':'valid','calibration_ref':'synthetic:physical'})
    batch=ImportBatch({'id':'s','kind':'simulated','units_description':canonical_json({'maintenance_coverage':'unknown'})}, {
      'assets':[{'id':'r','asset_type':'road','name':'Synthetic road'}],
      'components':[{'id':'c','asset_id':'r','component_type':'pavement','name':'Synthetic pavement',
        'road_class':'class_i','pavement_type':'asphalt',
        'applicability_json':{'jurisdiction':'CN','verified':True,'reference':'synthetic:register'}}],
      'inspections':inspections,'observations':observations})
    repo.apply_import(batch,operation_id='physical-fixture',expected_hash=repo.snapshot_hash())
    assessments=[assess_condition(repo,'c',as_of=AS_OF,standard_id='JTG 5210-2018',metrics=m)
                 for m in (['PCI'],['PCI','RQI'])]
    forecasts=[predict_condition(repo,'c',origin_time=AS_OF,horizon_months=12,model=fit_model([],kind=k))
               for k in ('persistence','past_trend')]
    return assessments,forecasts


def catalog():
    return {'version':'synthetic-quotes/1','currency':'CNY','quotes':{
      'longitudinal':{'action':'crack_sealing','quantity_unit':'m','unit_price':40,
        'source':'synthetic:quote-A','quoted_at':'2025-12-01T00:00:00+00:00','simulated':True,
        'pavement_types':['asphalt']},
      'pothole':{'action':'local_patching','quantity_unit':'m2','unit_price':180,
        'source':'synthetic:quote-B','quoted_at':'2025-12-01T00:00:00+00:00','simulated':True,
        'pavement_types':['asphalt']}}}
