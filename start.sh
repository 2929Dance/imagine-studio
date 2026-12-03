#!/usr/bin/env bash
# Open the local service control panel. Closing it leaves services running.
exec "$(dirname "${BASH_SOURCE[0]}")/scripts/start.sh" "$@"
