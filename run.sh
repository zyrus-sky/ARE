#!/usr/bin/env bash
# ARE (Agentic Research Engine) runner for macOS and Linux (run.ps1 is the Windows one; both do the same).
# Starts the FastAPI backend (:8000) and the Vite desktop UI (:1420).
#
#   ./run.sh               check, then start both servers and open the app
#   ./run.sh --check       only report what is installed and what is missing
#   ./run.sh --install     install missing Python and npm packages first (your choice; nothing installs without it)
#   ./run.sh --no-browser  do not open the browser
#
# Python: set ARE_PYTHON to pick an interpreter; otherwise the first of .venv, venv, python3.11, python3 and python
# that has the backend's packages is used.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

CHECK=0; INSTALL=0; BROWSER=1
for arg in "$@"; do
    case "$arg" in
        --check) CHECK=1 ;;
        --install) INSTALL=1 ;;
        --no-browser) BROWSER=0 ;;
        -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $arg (try --help)"; exit 2 ;;
    esac
done

if [ -t 1 ]; then C_OK=$'\e[32m'; C_WARN=$'\e[33m'; C_BAD=$'\e[31m'; C_HEAD=$'\e[36m'; C_END=$'\e[0m'
else C_OK=""; C_WARN=""; C_BAD=""; C_HEAD=""; C_END=""; fi
say()  { printf '%s\n' "${2:-}$1${C_END}"; }
ok()   { printf '%s\n' "  ${C_OK}[ok]      $1${C_END}"; }
warn() { printf '%s\n' "  ${C_WARN}[missing] $1${C_END}"; }
bad()  { printf '%s\n' "  ${C_BAD}[needed]  $1${C_END}"; }

say "==================================================" "$C_HEAD"
say "  ARE: Agentic Research Engine" "$C_HEAD"
say "==================================================" "$C_HEAD"

# ─── Python ─────────────────────────────────────────────────────────────────
REQUIRED=(fastapi uvicorn duckdb pyarrow pandas jinja2 markdown_it docx matplotlib)
OPTIONAL=("sentence_transformers:workspace map uses a local model (otherwise word overlap)"
          "umap:workspace map layout (otherwise PCA)"
          "lancedb:workspace map vector cache")
REQUIREMENT_FILES=(services/orchestrator/requirements.txt services/data/requirements.txt services/intake/requirements.txt
                   services/embeddings/requirements.txt services/reports/requirements.txt)

# missing_modules PYTHON MOD... : prints the modules that cannot be imported, comma-separated
missing_modules() {
    local exe="$1"; shift
    local list; list="$(printf "'%s'," "$@")"
    "$exe" -c "import importlib.util as u; print(','.join(m for m in [${list%,}] if u.find_spec(m) is None))" 2>/dev/null \
        || (IFS=,; echo "$*")
}

CANDIDATES=()
[ -n "${ARE_PYTHON:-}" ] && CANDIDATES+=("$ARE_PYTHON")
for venv in .venv venv; do [ -x "$ROOT/$venv/bin/python" ] && CANDIDATES+=("$ROOT/$venv/bin/python"); done
for cmd in python3.11 python3 python; do command -v "$cmd" >/dev/null 2>&1 && CANDIDATES+=("$(command -v "$cmd")"); done

PYTHON=""; FIRST=""
for c in "${CANDIDATES[@]+"${CANDIDATES[@]}"}"; do
    "$c" -c "import sys" >/dev/null 2>&1 || continue
    [ -z "$FIRST" ] && FIRST="$c"
    if [ -z "$(missing_modules "$c" fastapi uvicorn duckdb)" ]; then PYTHON="$c"; break; fi
done
[ -z "$PYTHON" ] && PYTHON="$FIRST"

say ""; say "Python"
if [ -z "$PYTHON" ]; then bad "no Python found. Install Python 3.11 and run again (or set ARE_PYTHON)."; exit 1; fi
ok "$PYTHON ($("$PYTHON" -c 'import platform; print(platform.python_version())'))"
MISSING="$(missing_modules "$PYTHON" "${REQUIRED[@]}")"
if [ -n "$MISSING" ] && [ "$INSTALL" = 1 ]; then
    say "  installing the backend's Python packages into $PYTHON ..." "$C_HEAD"
    for f in "${REQUIREMENT_FILES[@]}"; do [ -f "$f" ] && "$PYTHON" -m pip install -r "$f"; done
    "$PYTHON" -m pip install fastapi "uvicorn[standard]" duckdb pyarrow pandas jinja2 markdown-it-py python-docx matplotlib
    MISSING="$(missing_modules "$PYTHON" "${REQUIRED[@]}")"
fi
for m in "${REQUIRED[@]}"; do case ",$MISSING," in *",$m,"*) bad "Python package: $m" ;; esac; done
[ -z "$MISSING" ] && ok "backend packages (${REQUIRED[*]})"
OPT_NAMES=(); for o in "${OPTIONAL[@]}"; do OPT_NAMES+=("${o%%:*}"); done
OPT_MISSING="$(missing_modules "$PYTHON" "${OPT_NAMES[@]}")"
for o in "${OPTIONAL[@]}"; do case ",$OPT_MISSING," in *",${o%%:*},"*) warn "${o%%:*} : ${o#*:}" ;; esac; done

# ─── Node and the desktop app ───────────────────────────────────────────────
say ""; say "Desktop app"
NODE_MODULES="$ROOT/apps/desktop/node_modules"
# Use the manager that installed node_modules (or whose lockfile is present); npm otherwise
PKG=npm
if { [ -d "$NODE_MODULES/.pnpm" ] || [ -f apps/desktop/pnpm-lock.yaml ] || [ -f pnpm-lock.yaml ]; } && command -v pnpm >/dev/null 2>&1; then PKG=pnpm; fi
FRONTEND_OK=1
if ! command -v node >/dev/null 2>&1; then bad "Node.js 20 or newer"; FRONTEND_OK=0; else ok "node $(node -v) ($PKG)"; fi
if [ "$FRONTEND_OK" = 1 ] && [ ! -d "$NODE_MODULES" ]; then
    if [ "$INSTALL" = 1 ]; then say "  installing the desktop app's packages ..." "$C_HEAD"; (cd apps/desktop && "$PKG" install); fi
    if [ ! -d "$NODE_MODULES" ]; then bad "apps/desktop/node_modules (run ./run.sh --install)"; FRONTEND_OK=0; fi
fi
[ "$FRONTEND_OK" = 1 ] && [ -d "$NODE_MODULES" ] && ok "apps/desktop/node_modules"

# ─── Optional parts ─────────────────────────────────────────────────────────
say ""; say "Optional"
ENGINE="${ARE_CONTAINER_ENGINE:-podman}"
if command -v "$ENGINE" >/dev/null 2>&1; then
    if "$ENGINE" info >/dev/null 2>&1; then ok "$ENGINE (sandbox for paper blocks and pack tools)"
    else warn "$ENGINE is installed but not running (podman machine start); tools and blocks cannot run"; fi
else warn "$ENGINE : sandbox for paper blocks and pack tools"; fi
if command -v agy >/dev/null 2>&1; then ok "agy (planning, research, Find online)"; else warn "agy : the agents fall back to Claude (API key) or Ollama"; fi
if command -v ollama >/dev/null 2>&1; then ok "ollama (local model fallback)"; else warn "ollama : local model fallback"; fi
HUB="${HF_HOME:+$HF_HOME/hub}"; HUB="${HUB:-$HOME/.cache/huggingface/hub}"
if [ -d "$HUB/models--sentence-transformers--all-MiniLM-L6-v2" ]; then ok "all-MiniLM-L6-v2 in the local model cache (workspace map)"
else warn "all-MiniLM-L6-v2 not cached: the workspace map uses word overlap"; fi

READY=0; [ -z "$MISSING" ] && [ "$FRONTEND_OK" = 1 ] && READY=1
if [ "$CHECK" = 1 ]; then
    if [ "$READY" = 1 ]; then say "" ; say "Ready to run: ./run.sh" "$C_OK"; else say ""; say "Not ready: run ./run.sh --install" "$C_WARN"; fi
    exit 0
fi
if [ "$READY" != 1 ]; then say ""; say "Something required is missing (above). Run ./run.sh --install to install it." "$C_BAD"; exit 1; fi

# ─── Start ──────────────────────────────────────────────────────────────────
# pids_on PORT: the processes listening on a port (lsof, else fuser; nothing when neither is installed)
pids_on() {
    if command -v lsof >/dev/null 2>&1; then lsof -t -iTCP:"$1" -sTCP:LISTEN 2>/dev/null
    elif command -v fuser >/dev/null 2>&1; then fuser "$1/tcp" 2>/dev/null
    fi
}
# Free the ports, but only from an earlier ARE run (python or node), never another program
for port in 8000 1420; do
    for pid in $(pids_on "$port"); do
        name="$(ps -p "$pid" -o comm= 2>/dev/null | sed 's#.*/##')"
        case "$name" in
            python*|node)
                say "Stopping an earlier ARE process on port $port ($name $pid)" "$C_WARN"; kill "$pid" 2>/dev/null; sleep 1 ;;
            *)
                say "Port $port is used by ${name:-another program} ($pid); stop it and run again." "$C_BAD"; exit 1 ;;
        esac
    done
done

BACKEND_PID=""; FRONTEND_PID=""
cleanup() {
    trap - INT TERM EXIT
    say ""; say "Stopping ARE ..." "$C_WARN"
    for pid in $FRONTEND_PID $BACKEND_PID; do
        # the dev server starts children (esbuild, vite): stop the whole group, then the process itself
        kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null
    done
    wait 2>/dev/null
    say "Stopped." "$C_OK"
}
trap cleanup INT TERM EXIT

# wait_url URL SECONDS PID : true once the URL answers; false on timeout or when the process has stopped
wait_url() {
    local deadline=$(( $(date +%s) + $2 ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        if [ -n "${3:-}" ] && ! kill -0 "$3" 2>/dev/null; then return 1; fi
        if command -v curl >/dev/null 2>&1; then curl -s -o /dev/null --max-time 3 "$1" && return 0
        else "$PYTHON" -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=3)" "$1" 2>/dev/null && return 0; fi
        sleep 0.7
    done
    return 1
}

set -m      # each server in its own process group, so cleanup stops its children too
# The backend first: it takes a few seconds to load, and the app's /api calls fail until it answers
say ""; say "Starting the backend on http://127.0.0.1:8000 (this takes a few seconds) ..." "$C_OK"
STARTED=$(date +%s)
"$PYTHON" -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!
if ! wait_url "http://127.0.0.1:8000/docs" 120 "$BACKEND_PID"; then
    if kill -0 "$BACKEND_PID" 2>/dev/null; then say "The backend did not answer within 120 s; its output is above." "$C_BAD"
    else say "The backend stopped while starting; its error is above." "$C_BAD"; fi
    exit 1
fi
say "Backend ready in $(( $(date +%s) - STARTED )) s." "$C_OK"

say "Starting the desktop app on http://localhost:1420 ..." "$C_OK"
(cd apps/desktop && exec "$PKG" run dev) &
FRONTEND_PID=$!
UI_UP=0; wait_url "http://localhost:1420" 60 "$FRONTEND_PID" && UI_UP=1
say "==================================================" "$C_HEAD"
say "  API:      http://127.0.0.1:8000  (docs: /docs)" "$C_WARN"
if [ "$UI_UP" = 1 ]; then say "  App:      http://localhost:1420" "$C_WARN"; else say "  App did not answer within 60 s; see its output above" "$C_BAD"; fi
say "  Ctrl+C stops both." "$C_HEAD"
say "==================================================" "$C_HEAD"
if [ "$UI_UP" = 1 ] && [ "$BROWSER" = 1 ]; then
    if command -v open >/dev/null 2>&1 && [ "$(uname)" = Darwin ]; then open "http://localhost:1420"
    elif command -v xdg-open >/dev/null 2>&1; then xdg-open "http://localhost:1420" >/dev/null 2>&1 &
    fi
fi

# Run until either server stops (or Ctrl+C)
while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do sleep 1; done
