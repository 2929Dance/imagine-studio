# Sourced by start.sh and setup-backends.sh. Makes a Node.js that Vite 8 can run (20.19+ or 22.12+) the active one,
# using nvm and the repo's .nvmrc when the current Node is too old.

node_ok() {
  command -v node >/dev/null 2>&1 && node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>=23||(a===22&&b>=12)||(a===20&&b>=19)?0:1)' 2>/dev/null
}

# ensure_node <repo root> <install: 1 to let nvm download the version in .nvmrc>
ensure_node() {
  local root="$1" install="${2:-0}" nvm_sh="${NVM_DIR:-$HOME/.nvm}/nvm.sh" ver
  node_ok && return 0
  [ -s "$nvm_sh" ] && [ -f "$root/.nvmrc" ] || return 1
  ver="$(tr -d '[:space:]' <"$root/.nvmrc")"
  # nvm is a shell function and does not tolerate set -eu
  set +eu; . "$nvm_sh"
  nvm use --silent "$ver" >/dev/null 2>&1 || { [ "$install" = 1 ] && nvm install "$ver" && nvm use --silent "$ver"; }
  set -eu
  node_ok
}
