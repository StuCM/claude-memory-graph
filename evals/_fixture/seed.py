"""Seeds the throwaway graph and context log that every plugin eval case reads."""
import os
import sys
from pathlib import Path

from claude_memory_graph.store import MemoryStore

HOME = Path(os.environ["HOME"])
store = MemoryStore.open_or_create(HOME / ".claude" / "memory-graph" / "store")

PENCE = ("Decision", "Amounts stored as integer pence", {
    "rationale": "float rounding lost a penny on VAT splits and broke the Barclays reconciliation, so every amount is whole pence",
    "aliases": "money as integers, why not floats for prices, vat rounding"})
GOTCHA = ("Pattern", "Export drops the last row", {
    "description": "the csv export flushes before the final row is written; close the writer first",
    "aliases": "csv missing final line, export one row short, last ledger row absent"})
# Generic words only ("fix", "fixes", "all"): the wide tied band behind the audit's noise.
GENERIC = [
    ("Fix flaky tests by retrying them", "retrying hides a real fault; fix the ordering instead"),
    ("Fix all lint warnings in one pass", "lint warnings pile up when fixes are put off"),
    ("Apply all fixes in a single commit", "one commit per fix reads better than one for all"),
    ("Fixes need a changelog entry", "every fix goes in the changelog before release"),
    ("Fix typos in all docs together", "typo fixes are cheap to review when batched"),
    ("All fixes go through review", "no fix is merged without a second pair of eyes"),
    ("Batch fixes before each release", "gather the small fixes and ship them together"),
    ("Fix forward rather than revert", "a revert hides the fix that is still needed"),
]

# The scaffold's workspace is always named "cwd" and hookrun takes the session's project from that
# name, so the same project exists under both names for the session prime and proximity to work.
projects = [store.create_resource("Project", {"name": name, "description": "a tiny ledger with a csv export"})[1]
            for name in ("mini-ledger", "cwd")]
rows = [PENCE, GOTCHA] + [("Pattern", n, {"description": d}) for n, d in GENERIC]
for model, name, props in rows:
    iri = store.create_resource(model, {"name": name, **props})[1]
    for project in projects:
        store.create_link(iri, project, "affects", {})
store.save()

context = HOME / ".claude" / "context"
context.mkdir(parents=True, exist_ok=True)
(context / "mini-ledger__2026-12-01_10-00.md").write_text("""---
created: 2026-12-01T10:00
distilled: false
summary: "ledger ids"
---

## Key Points

- [10:05] Decision: Ledger rows keyed by ULID
  rationale: sortable ids let the importer resume after a crash without a cursor table
  affects: Project/mini-ledger
  concepts: ids, importer
  aliases: row identifiers, resumable import
""")
sys.stdout.write("seeded\n")
