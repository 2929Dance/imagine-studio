#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo 'uv was not found. Install uv and rerun setup-backends.sh.' >&2
  exit 1
fi
# Pin 3.12 so Ubuntu 22 (system python3.10) and similar hosts do not run setup on the distro Python.
uv python install 3.12
exec uv run --no-project --python 3.12 --offline python "$SCRIPT_DIR/setup_backends.py" "$@"
