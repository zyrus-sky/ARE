#!/usr/bin/env bash
set -e

# ARE — Agentic Research Engine Runner
# Starts both the FastAPI Orchestrator backend and the Vite frontend

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "==================================================="
echo "  Starting ARE (Agentic Research Engine) Services  "
echo "==================================================="

# 1. Determine Python command
PYTHON_CMD="python"
if command -v python3 &>/dev/null; then
    PYTHON_CMD="python3"
elif ! command -v python &>/dev/null; then
    echo "Error: Python is not installed or not in PATH."
    exit 1
fi

# 2. Determine Package Manager (pnpm or npm)
PACKAGE_MANAGER="npm"
if command -v pnpm &>/dev/null; then
    PACKAGE_MANAGER="pnpm"
fi

# Cleanup on exit
cleanup() {
    echo ""
    echo "Shutting down ARE services..."
    if [ -n "$BACKEND_PID" ]; then
        kill "$BACKEND_PID" 2>/dev/null || true
    fi
    if [ -n "$FRONTEND_PID" ]; then
        kill "$FRONTEND_PID" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
    echo "All services stopped."
}
trap cleanup SIGINT SIGTERM EXIT

echo "[1/2] Starting Orchestrator API backend on http://127.0.0.1:8000..."
$PYTHON_CMD -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

echo "[2/2] Starting Desktop Frontend on http://localhost:1420..."
cd apps/desktop
$PACKAGE_MANAGER run dev &
FRONTEND_PID=$!

cd "$SCRIPT_DIR"

echo "==================================================="
echo "  ARE is running!"
echo "  - Web UI: http://localhost:1420"
echo "  - API Backend: http://127.0.0.1:8000"
echo "  - Swagger Docs: http://127.0.0.1:8000/docs"
echo "  Press Ctrl+C to stop all services."
echo "==================================================="

# Keep script running
wait
