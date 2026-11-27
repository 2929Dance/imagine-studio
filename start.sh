#!/usr/bin/env bash
# Starts everything in this terminal; Ctrl+C stops it. Pass --daemon to detach, --stop to stop.
exec "$(dirname "${BASH_SOURCE[0]}")/scripts/start.sh" "$@"
