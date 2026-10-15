#!/usr/bin/env python3
"""Offline preview CLI. Explicit applies are restricted to existing temporary DBs."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from types import SimpleNamespace

# Direct script execution uses the same project modules as `python -m`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.infra.contracts import canonical_json
from services.infra.imports import generate_demo, prepare_legacy, prepare_ltpp
from services.infra.repository import InfraRepository


def _temporary_target(value):
    path = Path(value).resolve()
    root = Path(tempfile.gettempdir()).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError('--apply --db must point to an existing migrated temporary database under ' + str(root))
    if not path.is_file():
        raise ValueError('--apply requires an existing explicitly migrated temporary database; no automatic migration')
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, choices=('ltpp','legacy','demo'))
    parser.add_argument('--input', type=Path, help='Export CSV/JSONL or existing legacy database')
    parser.add_argument('--mapping', type=Path, help='Explicit export mapping JSON')
    parser.add_argument('--seed', type=int, default=20261012)
    parser.add_argument('--assets', type=int, default=3)
    parser.add_argument('--db', type=Path, help='Optional existing migrated target for snapshot binding; required with --apply')
    parser.add_argument('--apply', action='store_true', help='Apply only to an existing migrated temporary database')
    parser.add_argument('--operation-id')
    parser.add_argument('--expected-hash')
    args = parser.parse_args(argv)
    try:
        if args.apply:
            if not args.db or not args.operation_id or not args.operation_id.strip() or not args.expected_hash:
                raise ValueError('--apply requires --db, --operation-id and --expected-hash')
            if not re.fullmatch(r'[0-9a-f]{64}', args.expected_hash):
                raise ValueError('--expected-hash must be a 64-character SHA-256 digest')
            target = _temporary_target(args.db)
        if args.source == 'demo':
            batch = generate_demo(args.seed,args.assets)
        elif args.source == 'ltpp':
            if args.input is None or args.mapping is None:
                raise ValueError('--source ltpp requires --input and --mapping')
            batch = prepare_ltpp(args.input,json.loads(args.mapping.read_text(encoding='utf-8')))
        else:
            if args.input is None:
                raise ValueError('--source legacy requires --input pointing to an existing legacy database')
            batch = prepare_legacy(SimpleNamespace(db_path=args.input))
        if batch.errors:
            print(canonical_json({'mode':'preview','batch':batch.to_dict()}))
            print(f'error: {len(batch.errors)} preparation error(s); see original row and reason in preview',file=sys.stderr)
            return 2
        # Read-only snapshot lookup never creates a nonexistent target. No migrate.
        if args.db is not None and args.db.exists():
            repo = InfraRepository(args.db)
            observed_hash = repo.snapshot_hash()
            batch = replace(batch,target_snapshot_hash=args.expected_hash if args.apply else observed_hash)
        if args.apply:
            receipt = InfraRepository(target).apply_import(batch,operation_id=args.operation_id,
                                                         expected_hash=args.expected_hash)
            print(canonical_json({'mode':'applied','batch':batch.to_dict(),'receipt':receipt.to_dict()}))
        else:
            print(canonical_json({'mode':'preview','batch':batch.to_dict()}))
        return 0
    except (ValueError, TypeError, OSError, sqlite3.Error, UnicodeError) as exc:
        print('error: ' + str(exc),file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
