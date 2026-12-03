#!/usr/bin/env bash
# Runs the plugin evals. The .venv must hold copies, not hard links: the runner
# refuses a plugin tree with a multiply-linked file (UV_LINK_MODE=copy uv sync).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec claude plugin eval . --scaffold --trust-plugin --no-publish --runs 3 --threshold 0.8 \
  --allow-tools 'mcp__plugin_memory-graph_memory-graph__*' "$@"
