"""Reproduce descriptive SDR40 IRI evaluation using a disposable database only."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from services.infra.contracts import canonical_json
from services.infra.imports import prepare_ltpp
from services.infra.prediction import evaluate_samples, sample_report
from services.infra.repository import InfraRepository

TRAIN_CUTOFF = '2000-01-01T00:00:00+00:00'
VALIDATION_CUTOFF = '2014-06-30T00:00:00+00:00'
TEST_CUTOFF = '2022-01-01T00:00:00+00:00'


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True,type=Path)
    parser.add_argument('--training-cutoff',default=TRAIN_CUTOFF)
    parser.add_argument('--validation-cutoff',default=VALIDATION_CUTOFF)
    parser.add_argument('--test-cutoff',default=TEST_CUTOFF)
    parser.add_argument('--output',type=Path,help='Optional local JSON evidence file')
    args=parser.parse_args(argv)
    try:
        manifest_bytes=args.manifest.read_bytes()
        manifest=json.loads(manifest_bytes)
        verified=[]
        for entry in manifest['committed_evidence']:
            path=ROOT/entry['path']
            data=path.read_bytes()
            if len(data)!=entry['bytes'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:
                raise ValueError('Committed source evidence hash mismatch: '+entry['path'])
            verified.append({'path':entry['path'],'sha256':entry['sha256']})
        subset=ROOT/manifest['path_conventions']['committed_subset_directory']
        mapping_path=ROOT/'tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json'
        mapping=json.loads(mapping_path.read_text(encoding='utf-8'))
        batch=prepare_ltpp(subset/'iri_per_run_joined.jsonl',mapping)
        if batch.errors:
            raise ValueError('Real source preparation failed: '+canonical_json(batch.errors))
        # Deterministic import anchor for reproduction, explicitly not availability.
        source=dict(batch.source,imported_at=manifest['retrieved_at_utc']+'T00:00:00+00:00')
        batch=replace(batch,source=source,content_hash='',target_snapshot_hash='')
        with tempfile.TemporaryDirectory(prefix='infrapilot-t4-') as temp:
            repo=InfraRepository(Path(temp)/'evaluation.db')
            repo.migrate()
            repo.apply_import(batch,operation_id='offline-public-sdr40',expected_hash=repo.snapshot_hash())
            before=repo.snapshot_hash()
            samples=sample_report(repo,metric='iri')
            evaluation=evaluate_samples(samples['rows'],training_cutoff=args.training_cutoff,
                validation_cutoff=args.validation_cutoff,test_cutoff=args.test_cutoff)
            if repo.snapshot_hash()!=before:
                raise ValueError('Evaluation unexpectedly modified business state')
        observations=batch.entities['observations']
        counts=evaluation['forward_time']['counts']
        cohort=' / '.join(f"{counts[part]['sample_count']} {part}" for part in ('train','validation','test'))
        cohort=cohort.replace(' train /',' training /')
        report={'mode':'offline_public_source_disposable_database',
            'data_availability':{'repeat_run_count':len(batch.entities['inspections']),
                'original_measurement_count':len(observations),
                'policy_valid_measurement_count':sum(r['quality_flag']=='valid' for r in observations),
                'missing_measurement_count':sum(r['value'] is None for r in observations),
                'longitudinal_date_count':samples['longitudinal_date_count'],
                'asset_count':samples['asset_count'],'eligible_pair_count':len(samples['rows']),
                'known_intervened_pair_count':len(samples['intervened']),
                'unknown_coverage_pair_count':sum(r['maintenance_coverage']=='unknown' for r in samples['rows']),
                'no_target_count':len(samples['no_target'])},
            'sample_report':samples,'evaluation':evaluation,
            'provenance':{'manifest_sha256':hashlib.sha256(manifest_bytes).hexdigest(),
                'mapping_sha256':hashlib.sha256(mapping_path.read_bytes()).hexdigest(),
                'verified_committed_evidence':verified,'dataset_version':source['dataset_version'],
                'source_counts':samples['source_counts'],
                'release_date_discrepancy':manifest['release_date_discrepancy'],
                'reproduction_import_anchor':source['imported_at']},
            'limitations':samples['limitations']+[
                'Only one section is available: new-section holdout is insufficient_data.',
                f'The fixed {cohort} eligible-pair cohort is tiny; complete means the evaluation executed, not prediction effectiveness proven.',
                'All six eligible real windows have unknown maintenance coverage; their errors are reported separately from known-complete coverage.',
                'No historical publication/ingestion timeline is reconstructed from observation dates or current SDR40 release.']}
        output=json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n'
        if args.output:
            args.output.write_text(output,encoding='utf-8')
        print(output,end='')
        return 0
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        print('error: '+str(exc),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
