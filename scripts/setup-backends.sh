#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo 'uv was not found. Install uv and rerun setup-backends.sh.' >&2
  exit 1
fi
exec uv run --no-project --offline python "$SCRIPT_DIR/setup_backends.py" "$@"
