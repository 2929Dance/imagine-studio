#!/usr/bin/env bash
# Open the local service control panel. Choose services and network access in the browser.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  echo 'uv was not found. Install uv, then run this launcher again.' >&2
  exit 1
fi
# Pin 3.12 so Ubuntu 22 (system python3.10) and similar hosts do not run the launcher on the distro Python.
uv python install 3.12
uv_python=(uv run --no-project --python 3.12 --offline python)
direct_action=0
check_args=()
case " $* " in
  *" --action stop "*|*" --action restart "*|*" --action cancel "*) direct_action=1 ;;
esac
for arg in "$@"; do
  case "$arg" in
    --stop|--restart|--cancel|-Stop|-Restart|-Cancel) direct_action=1 ;;
    --rendering-only|-RenderingOnly) check_args+=(--rendering-only) ;;
    --mode|-Mode)
      next=1
      ;;
    *) if [ "${next:-0}" = 1 ]; then check_args+=(--mode "$arg"); next=0; fi ;;
  esac
done
if [ "$direct_action" = 0 ]; then
  state="$("${uv_python[@]}" "$ROOT/scripts/setup_check.py" "${check_args[@]}")"
  mapfile -t lines <<<"$state"
  if [ "${#lines[@]}" -gt 1 ]; then
    printf 'Setup is incomplete for %s mode:\n' "${lines[0]}" >&2
    printf '  %s\n' "${lines[@]:1}" >&2
    read -r -p 'Start setup now? [y/N] ' answer
    if [[ "$answer" =~ ^([yY]|[yY][eE][sS])$ ]]; then
      setup_args=()
      [ "${lines[0]}" = web ] && setup_args+=(--web-only)
      bash "$ROOT/scripts/setup-backends.sh" "${setup_args[@]}"
    fi
  fi
fi
exec "${uv_python[@]}" "$ROOT/scripts/launcher.py" "$@"
