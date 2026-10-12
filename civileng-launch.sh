#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$HERE/main.py" ]]; then PROJECT="$HERE"; else PROJECT="$HERE/CivilEngSystem"; fi
if [[ -n "${CIVILENG_PYTHON:-}" ]]; then PYTHON="$CIVILENG_PYTHON"
elif [[ -x "$PROJECT/.venv/bin/python" ]]; then PYTHON="$PROJECT/.venv/bin/python"
else PYTHON="$(dirname "$PROJECT")/civileng-system-venv/bin/python"; fi
if [[ ! -x "$PYTHON" ]]; then echo "Python environment not found. Follow RESTORE.md or set CIVILENG_PYTHON." >&2; exit 1; fi
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$PROJECT/.runtime/cache}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-$PROJECT/.runtime/matplotlib}"
export YOLO_CONFIG_DIR="${YOLO_CONFIG_DIR:-$PROJECT/.runtime/ultralytics}"
mkdir -p "$XDG_CACHE_HOME" "$MPLCONFIGDIR" "$YOLO_CONFIG_DIR"
cd "$PROJECT"
exec "$PYTHON" main.py "$@"
