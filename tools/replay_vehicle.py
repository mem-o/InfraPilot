"""Replay CSV/JSONL recording to stdout; never connect to a business database."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from services.infra.vehicle import replay_vehicle


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('--mapping',type=Path,help='Explicit source and column mapping JSON; defaults to simulated canonical replay')
    args=parser.parse_args(argv)
    try:
        config=json.loads(args.mapping.read_text(encoding='utf-8')) if args.mapping else None
        records=[]
        summary=replay_vehicle(args.input,on_record=records.append,mapping=config)
    except (ValueError, OSError, UnicodeError) as exc:
        print(json.dumps({'status':'failed','reason':str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    print(json.dumps({'summary':summary,'records':records},ensure_ascii=False,indent=2,allow_nan=False))
    return 1 if summary['rejected'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
