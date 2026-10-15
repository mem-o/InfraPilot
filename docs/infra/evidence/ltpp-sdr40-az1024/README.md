# Genuine FHWA SDR40 import evidence

These are public source extracts for Arizona `STATE_CODE=4`, `SHRP_ID="1024"`,
not invented fixtures or a trained/evaluated forecasting dataset. Original
release and MDB hashes are in `../../source-manifest.json`. The release identity
is SDR40: the portal labels it September 2026 while the archive citation says
August 2026. Both observations are retained rather than inventing a publication day.

## Attribution and access evidence

[FHWA's Data.gov dataset record](https://catalog.data.gov/dataset/long-term-pavement-performance-ltpp)
was checked on 2026-10-14. It identifies public access and supplies
`https://www.usa.gov/government-works` as its license URL. That URL redirects to
[USA.gov's government-materials guidance](https://www.usa.gov/government-copyright),
which warns that not every item on a federal website is an unrestricted government
work. This records the dataset's supplied access/license evidence; it is not a
blanket license or an endorsement by FHWA. The unmodified archive citation is
preserved in `Recommended Citation.txt` (Windows-1252 bytes). No login or
click-through agreement was required in the observed official download flow.

The original downloads came from the
[official SDR portal](https://infopave.fhwa.dot.gov/Data/StandardDataRelease/).
Only this small attributable data extract and extraction scripts are included.
Large archives/MDBs and the separately referenced JTG standard PDF are not included.

## Records and limitations

- `MON_HSS_*`, `MNT_IMP`, `RHB_IMP`, `EXPERIMENT_SECTION`, and the dictionary/code
  tables are selected source records. JSONL preserves source nulls and floating
  representations; CSV blanks mean null, not zero.
- `iri_per_run_joined` is a relational join of profile/run/visit tables by original
  keys. It has 120 repeat runs over 24 actual dates, not 120 independent dates.
- `maintenance_events_joined` retains 7 maintenance and 1 rehabilitation event,
  original source keys, and descriptions from the same-release code dictionary.
  Missing events do not establish no treatment; coverage remains unknown.
- `iri_per_visit_derived` is an explicitly derived mean of repeated MRI runs.
  `calendar_9_to_15_month_pair_examples` demonstrates date selection, not a model
  or an accepted evaluation split. Three of its nine windows have known treatment.
- One section cannot establish held-out-section prediction quality. The release
  and later load dates do not establish historical real-time availability.
- Source quality code E is preserved, not treated as proof of error-free data.
  This US section supplies neither a Chinese road class nor JTG survey compliance.
- Date/timezone conventions, source precision caveats, and source keys are retained
  by the explicit application mapping in
  `tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json` (repository-root relative).

## Reproduction

The application import test uses the committed joined JSONL and mapping, with a
temporary migrated database. Run from the repository root:

```sh
python -m unittest discover -s tests -p 'test_infra_imports.py' -v
python tools/prepare_infra_data.py --source ltpp \
  --input docs/infra/evidence/ltpp-sdr40-az1024/iri_per_run_joined.jsonl \
  --mapping tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json
```

The CLI only previews by default. It neither downloads nor migrates a database.

For extraction from original MDBs, use a separate scratch directory, not this
evidence directory. Copy `extract_source_tables.py` and `build_subset.py` there;
place the original files at the `raw/...` paths listed in the source manifest.
With `access-parser==0.0.6` and `construct==2.10.70` in an isolated environment,
run the extractor, then `python build_subset.py`. It writes whole-table JSON
intermediates beside the scripts and selected exports under `minimal_subset/`.
Compare the selected output hashes to the manifest. These parser dependencies
are extraction tools, not application runtime dependencies. No second Access
engine was used, so cross-parser validation is not claimed.
