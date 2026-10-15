# Synthetic offline import fixtures

Every row in these CSV/JSON files is invented for automated tests. These are not
FHWA downloads, not an actual LTPP subset, and not real-data acceptance evidence.
The fixture source kind is `simulated`. The layout merely exercises the documented
CSV/JSONL export adapter. Real LTPP release packages can contain Access databases;
this adapter does not read MDB/ACCDB/ZIP files.

`ltpp_sdr40_az1024_mapping.json` is a real-source configuration, not a synthetic
data fixture. It explicitly targets the genuine SDR40 extracted tables preserved
under `docs/infra/evidence/ltpp-sdr40-az1024/`; actual and synthetic acceptance are
separate. The configuration preserves all repeat runs and source QC/date caveats.
