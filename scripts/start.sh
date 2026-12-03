#!/usr/bin/env bash
# Open the local service control panel. Choose services and network access in the browser.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  echo 'Imagine Studio needs Python 3.10+ for its launcher. Install Python and run setup first.' >&2
  exit 1
fi
exec python3 "$ROOT/scripts/launcher.py" "$@"
