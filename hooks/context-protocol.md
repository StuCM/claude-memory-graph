# Memory Graph: Recall First (memory-graph plugin)

Before re-deriving knowledge with codebase searches, big greps, or re-investigation, check the memory graph:

- **If the memory tools are deferred**, load them in one call before anything else: `ToolSearch` with query `select:mcp__plugin_memory-graph_memory-graph__memory_recall,mcp__plugin_memory-graph_memory-graph__memory_search,mcp__plugin_memory-graph_memory-graph__memory_ask,mcp__plugin_memory-graph_memory-graph__memory_query`. A deferred tool that is never loaded is a recall that never happens.

- **At the start of substantive work**: `memory_recall` the current project (model Project, name = working-directory basename) and the user. This surfaces past decisions, known gotchas, constraints, and preferences in one call.
- **Before investigating a problem**: `memory_ask` it ("what gotchas apply to quartz?", "why did we choose X?") or `memory_search` the symptom: a gotcha may already be recorded with its fix and rationale.
- **When it needs digging** (the question touches several decisions or projects, or an injected memory pointer looks relevant but thin): hand it to the **memory-researcher** agent. It follows the links across projects and returns a short brief with exact names, without filling this conversation with lookups.
- **Injected pointers** ("Memory may bear on this…") are nominations, not answers: you judge. Recall one if it bears on the task, delegate if it needs digging, ignore it if it doesn't.
- **Scope discipline**: the graph answers *why/what-do-we-know* questions (decisions, rationale, gotchas, preferences, project relationships). Code-structure questions (where is X defined, who calls Y) still belong to code search tools.
- If recall returns nothing relevant, proceed normally — and consider whether what you then learn belongs in the graph.

# Conversation Context Tracking (memory-graph plugin)

Maintain a running context file during every conversation. It serves two purposes:
1. **Handoff** — any LLM can read it to pick up in-progress work
2. **Distillation** — `/memory-graph:distill` extracts key knowledge into the long-term memory graph

## When to write
- **Start of conversation:** create the file with frontmatter and a brief note on what the user wants
- **After every significant interaction**, append. Significant means: a decision was made, a problem was solved, the user corrected you or stated a preference, an architectural choice was discussed, something non-obvious was discovered, or the scope changed
- You MUST update the file regularly, not just once at the start. If 3+ meaningful exchanges have happened since your last update, you are overdue

## File format
Location: `~/.claude/context/<project-name>__YYYY-MM-DD_HH-MM.md` where `<project-name>` is the basename of the working directory. Single global directory — do NOT create context dirs inside project repos.

```markdown
---
created: YYYY-MM-DDTHH:MM
distilled: false
summary: "<one-line summary, updated as the session evolves>"
---

## Key Points

- [HH:MM] Decision: Use pyoxigraph over rdflib
  rationale: native quad store; rdflib named-graph handling too slow
  affects: Project/claude-memory-graph
  concepts: rdf, storage
  aliases: rdf store choice, oxigraph, sparql joins are slow
- [HH:MM] Problem: encountered X, resolved by Y
- [HH:MM] User preference: prefers X approach
```

Entries come in two shapes:
- **Narrative** — a single bullet line, as in the last two examples. Frictionless; mid-session wrongness and churn are fine.
- **Structured** — the bullet plus indented `key: value` lines mirroring the graph shape: properties (`rationale`, `description`, `aliases`, …), links written as `relation: Model/name` (e.g. `affects: Project/claude-memory-graph`), and `concepts:` as a comma list. Use this shape whenever the point is graph-worthy — a Decision, Pattern, or preference likely to outlive the session. You know the shape *now*; writing it here lets distill promote it directly instead of re-deriving it from prose. If understanding evolves, restate the same `Type: name` bullet later with new values (the latest wins); a reversal adds `supersedes: Decision/<old name>`.
  **The head text after `Type:` becomes the node's name in the graph, so keep it to seven words or fewer** — an identifier, not a summary. `Problem: tm65point blanks short values`, not `Problem: the tm65point widget is broken for any value that is not already 11 chars`. Every word of a name joins the retrieval vocabulary, so a sentence-shaped name makes recall noisier for every other node; put the detail in `description:`/`rationale:` and the phrasings in `aliases:`.
  **`aliases:` are how this gets found again**: 2–4 phrasings in the words someone uses when they run into it *next time*, which is usually the symptom as it's noticed, not the fix ("map shows deleted features", "worker keeps restarting"). Recall matches on meaning as well as words, but only against what's written here.

## What to capture
Decisions and their rationale (the *why*), problems and their fixes, user preferences and corrections, non-obvious discoveries, scope changes — plus two kinds of code knowledge:
- **Codebase orientation**: how and where things are stored, located, and wired at convention level (state layout, persistence formats, how subsystems connect) — the map a cold session would otherwise re-derive.
- **Investigation findings**: when answering a where/how question took a real dig (many greps and file reads, not a lookup), record the *answer* as a structured entry — the path/flow with its file paths and symbols in the description, the question phrasings as `aliases`, and an `anchorPath`. What was expensive once will be expensive again; the entry is what lets memory short-circuit the next dig. When the location embodies a decision, link them: `manifestsIn: Pattern/<layout name>` under the Decision's entry, so recall traverses from the why to the exact files.

Do NOT capture routine actions, symbol-level facts a single grep answers (where a function is defined, who calls it), anything obvious from code/git history, task status (dispatched, merged, running, restarted, worker started — git and the crew board hold it; never log it), or full code snippets (reference file paths instead).

Facts with zero churn risk — an explicit user correction or stated preference — may additionally be written straight to the memory graph (memory_store_resource / memory_store_concept + memory_link) at the moment they happen. Everything else goes through distillation.

## Lifecycle
- Maximum 5 active context files in `~/.claude/context/`
- Never delete context files — archive to `~/.claude/context/archive/` with `mv -n`, adding `__<HHMMSS>` to the name if it is taken
- When creating a new file would exceed the limit, archive the oldest `distilled: true` file
- Never archive a `distilled: false` file; if 3+ undistilled files have accumulated, suggest the user run `/memory-graph:distill`
