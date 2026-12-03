#!/usr/bin/env bash
# Starts llama-server, ComfyUI, the backend API and the Vite frontend (http://127.0.0.1:5173); skips any that already answer on their port.
# Usage: scripts/start.sh [--mode all|render|web] [--render-host <address>] [--model <gguf filename in backend/models>] [--listen-all] [--daemon] [--stop]
#   default: stays in the terminal streaming logs; Ctrl+C stops what it started.  --daemon: start detached and return.
#   --listen-all: expose the UI only. --render-host: bind ComfyUI and llama.cpp (default 127.0.0.1; trusted networks only).
set -euo pipefail

MODEL='gemma-4-31B-it-UD-IQ2_M.gguf' MODE=all DAEMON=0 STOP=0 UI_HOST=127.0.0.1 RENDER_HOST=127.0.0.1
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="${2:?--mode requires all, render or web}"; shift ;;
    --render-host) RENDER_HOST="${2:?--render-host requires an address}"; shift ;;
    --model) MODEL="$2"; shift ;;
    --listen-all) UI_HOST=0.0.0.0; export IMAGINE_LISTEN_ALL=1 ;;
    --daemon) DAEMON=1 ;;
    --stop) STOP=1 ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
case "$MODE" in
  all|render|web) ;;
  *) echo "unknown mode: $MODE (expected all, render or web)" >&2; exit 2 ;;
esac
if [ "$MODE" = web ]; then export IMAGINE_WEB_ONLY=true; fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$ROOT/scripts/node-env.sh"
if [ "$STOP" = 0 ] && [ "$MODE" != render ] && ! ensure_node "$ROOT" 0; then
  echo "Node.js $(node -v 2>/dev/null || echo 'not found') is too old for the frontend (Vite 8 needs 20.19+ or 22.12+). Run scripts/setup-backends.sh (installs it via nvm if available) or install a newer Node, then re-run." >&2
  exit 1
fi
if [ -f "$ROOT/.listen" ]; then UI_HOST=0.0.0.0; export IMAGINE_LISTEN_ALL=1; fi
LOGS="$ROOT/engines/logs"
PIDS="$ROOT/engines/pids"
mkdir -p "$LOGS" "$PIDS"
export UV_LINK_MODE=copy

# name | port | working dir | command
SERVICES=(
  "llama|8080|$ROOT|$ROOT/engines/llama.cpp/llama-server -m $ROOT/backend/models/$MODEL -ngl 999 -fa on -c 3072 -np 1 -b 2048 -ub 512 -ctk q8_0 -ctv q8_0 -t 8 -tb 16 --jinja --reasoning off --temp 1.0 --top-k 64 --top-p 0.95 --min-p 0 --repeat-penalty 1.0 -n 2800 --no-context-shift --host $RENDER_HOST --port 8080"
  "comfy|8188|$ROOT/engines/ComfyUI|$ROOT/engines/ComfyUI/.venv/bin/python main.py --port 8188 --listen $RENDER_HOST --disable-auto-launch --preview-method auto"
  "backend|8000|$ROOT/backend|uv run --link-mode=copy uvicorn app.main:app --port 8000"
  "frontend|5173|$ROOT/frontend|node node_modules/vite/bin/vite.js --host $UI_HOST --port 5173 --strictPort"
)

listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# PIDs listening on a TCP port (ss, then lsof, then fuser)
port_pids() {
  { ss -ltnpH "sport = :$1" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2
    command -v ss >/dev/null 2>&1 || lsof -t -iTCP:"$1" -sTCP:LISTEN 2>/dev/null \
      || fuser "$1/tcp" 2>/dev/null | tr -s ' ' '\n'
  } | sort -u
}

started=()
for entry in "${SERVICES[@]}"; do
  IFS='|' read -r name port dir cmd <<<"$entry"
  case "$MODE:$name" in
    render:backend|render:frontend|web:llama|web:comfy) continue ;;
  esac
  pidfile="$PIDS/$name.pid"
  if [ "$STOP" = 1 ]; then
    if [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
      kill -- "-$(cat "$pidfile")" 2>/dev/null || kill "$(cat "$pidfile")" 2>/dev/null || true
      echo "$name: stopped"
    elif listening "$port"; then
      # not started by this script (or the pid file is stale): stop whatever owns the port
      pids="$(port_pids "$port" | tr '\n' ' ')"
      if [ -n "${pids// /}" ] && kill $pids 2>/dev/null; then echo "$name: stopped (pid $pids)"
      else echo "$name: running on :$port but could not be stopped; stop it manually"; fi
    fi
    rm -f "$pidfile"
    continue
  fi
  if listening "$port"; then echo "$name: already running on :$port"; continue; fi
  # setsid gives each service its own process group so the whole tree can be stopped
  (cd "$dir" && exec setsid nohup $cmd) >"$LOGS/$name.out.log" 2>"$LOGS/$name.err.log" </dev/null &
  echo $! >"$pidfile"
  started+=("$name")
  echo "$name: starting on :$port (logs in engines/logs)"
done

if [ "$STOP" = 1 ] || [ "$DAEMON" = 1 ] || [ ${#started[@]} -eq 0 ]; then exit 0; fi

stop_started() {
  trap - INT TERM EXIT
  for name in "${started[@]}"; do
    pid="$(cat "$PIDS/$name.pid" 2>/dev/null || true)"
    [ -n "$pid" ] && kill -- "-$pid" 2>/dev/null || true
    rm -f "$PIDS/$name.pid"
    echo "$name: stopped"
  done
  [ -n "${tail_pid:-}" ] && kill "$tail_pid" 2>/dev/null || true
}
trap 'stop_started; exit 0' INT TERM
trap stop_started EXIT

echo
echo "Running in the foreground: Ctrl+C stops the services started by this run (use --daemon to detach)."
files=()
for name in "${started[@]}"; do files+=("$LOGS/$name.out.log" "$LOGS/$name.err.log"); done
tail -n 0 -F "${files[@]}" &
tail_pid=$!

# until every started service has exited
while :; do
  alive=0
  for name in "${started[@]}"; do
    pid="$(cat "$PIDS/$name.pid" 2>/dev/null || true)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && alive=1
  done
  [ "$alive" = 1 ] || break
  sleep 1
done
