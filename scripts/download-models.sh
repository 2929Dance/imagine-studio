#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo 'uv was not found. Install uv and rerun download-models.sh.' >&2
  exit 1
fi
uv python install 3.12
exec uv run --project "$ROOT/backend" --python 3.12 python "$ROOT/backend/tools/download_models.py" "$@"
