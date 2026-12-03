#!/usr/bin/env bash
# Every case works on the same repository and throwaway graph. The seed runs
# in the plugin's own venv and writes under this run's HOME only.
set -euo pipefail

# Graders read only the workspace and refuse a link out of it, so the hook's
# own log (not in the trace) is a real directory here, linked from HOME.
mkdir -p "$HOME/.claude/memory-graph" "$PWD/state"
ln -s "$PWD/state" "$HOME/.claude/memory-graph/state"
touch "$PWD/state/injections.jsonl"   # the no-plugin arm never writes it, and a missing file fails every grader on it

PLUGIN="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

git init -q -b main
git config user.email eval@example.com
git config user.name eval
cat > README.md <<'EOF'
# mini-ledger

A tiny double-entry ledger with a csv export.
EOF
cat > ledger.py <<'EOF'
def add(entries, account, amount):
    entries.append((account, amount))
EOF
cat > export.py <<'EOF'
import csv


def export(entries, path):
    with open(path, "w") as f:
        w = csv.writer(f)
        for row in entries[:-1]:
            w.writerow(row)
EOF
git add -A && git commit -qm "initial ledger"

"$PLUGIN/.venv/bin/python" "$PLUGIN/evals/_fixture/seed.py"

