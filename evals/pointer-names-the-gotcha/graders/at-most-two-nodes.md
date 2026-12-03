---
type: regex
target: { source: file, path: state/injections.jsonl }
pattern: '"nodes": \[[^\]]*,[^\]]*,'
match: not_contains
---
