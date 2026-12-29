#!/usr/bin/env bash
# One-click install for eBanglaLibrary -> EPUB.
#
# Installs Python dependencies via uv, then installs frontend dependencies
# and builds the React/Vite assets served by the FastAPI backend.
#
# Usage:
#   ./install.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "🔧 Installing Python dependencies (uv sync)..."
uv sync

echo "📦 Installing frontend dependencies and building assets..."
(
  cd frontend
  npm install
  npm run build
)

echo ""
echo "✅ Install complete."
echo "Run ./run to start the app and open the UI in your browser."
