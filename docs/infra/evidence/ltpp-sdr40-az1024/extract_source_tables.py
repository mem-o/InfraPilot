"""Re-extract auditable reference tables from original SDR40 MDBs; no application writes.
Run: PYTHONPATH=./parser_deps python extract_source_tables.py
Then: python build_subset.py
"""
from pathlib import Path
import json
from access_parser import AccessParser
p=Path(__file__).resolve().parent
sources=[
 ('raw/SDR40 - MONITORING/Monitoring.mdb',['MON_HSS_PROFILE_SECTION','MON_HSS_VISIT_NO','MON_HSS_RUN_NO']),
 ('raw/MAINT_REHAB/Maint_Rehab.mdb',['MNT_IMP','RHB_IMP']),
 ('raw/SDR40 - ADMINISTRATION/Administration.mdb',['INFOPAVE_LTPPDD','INFOPAVE_LTPPTD','CODES','EXPERIMENT_SECTION']),
]
for path,names in sources:
 db=AccessParser(str(p/path))
 for name in names:
  table=db.parse_table(name)
  assert len({len(v) for v in table.values()})==1, name
  (p/(name+'.json')).write_text(json.dumps(table,default=str,ensure_ascii=False))
  print(name,len(next(iter(table.values()))))
