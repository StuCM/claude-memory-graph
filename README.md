# claude-memory-graph

An [Arches](https://www.archesproject.org/)-inspired RDF knowledge-graph MCP server giving Claude Code persistent, structured long-term memory. Facts are stored as typed resources (Person, Project, Decision, Pattern, …) in per-instance named graphs, connected by cross-links and shared concept nodes, so recall can traverse multi-hop chains ("what decisions affect the projects Stuart works on?") instead of grepping flat notes.

- **Storage:** in-memory [pyoxigraph](https://pypi.org/project/pyoxigraph/) triple store, persisted as NQuads after every mutation (atomic write). Default location `~/.claude/memory-graph/store/graph.nq` — human-readable, greppable, diffable.
- **Self-extending ontology:** the LLM must reuse the built-in relations; if none fits it can add a new one (with a description and provenance timestamp) that persists in the schema graph.
- **Token-lean:** tool outputs are terse text designed for LLM consumption — no IRIs, no timestamps, no pretty-printed JSON.

## Install

Needs Claude Code **2.1.287 or later** (it loads plugin mods) and
[uv](https://docs.astral.sh/uv/) on your PATH.

```sh
claude plugin marketplace add StuCM/claude-memory-graph
claude plugin install memory-graph@claude-memory-graph --scope user
```

(The installer notes four settings "not yet set": all have defaults, and the two
server ones stay empty unless you host your memory; see
[Settings](#settings-config).) Start a new session. That's the whole install: the plugin
brings the MCP server, the
`/memory-graph:distill` and `/memory-graph:ingest` skills, and a mod
([hooks/register.ts](hooks/register.ts)) that runs memory for every session:

- **session start** — injects the context-log protocol and a short, ranked summary of
  what memory knows about this project;
- **every prompt** — when a memory matches the prompt (by words or by meaning), a
  one-line pointer saying why it matched; Claude decides whether to open it, and it can
  hand anything that needs digging to the **memory-researcher** agent. Silence otherwise;
- **end of each turn** — blocks once when the context log has fallen behind, or after a
  long investigation, so the knowledge gets written down;
- **compaction** — tells the summariser to keep what isn't in the log yet;
- writes to `~/.claude/context/` are pre-approved (real-path checked; `Bash` is never
  covered), so the capture loop doesn't become a permission prompt every few turns.

The first prompt of the first session takes a few seconds while uv builds the plugin's
environment. To check everything is live, run `claude-memory-graph doctor`, or open the
pane (`/graph-panel`) and look at its **State** tab.

**Upgrading from 0.13 or earlier:** the hooks used to be registered by hand in
`~/.claude/settings.json` and the separate `hook-kit` plugin. Both are retired: delete the
memory-graph entries (`dispatch.sh`, `session-start.sh`, `allow-context-writes.sh`) from
the `"hooks"` block of your settings and uninstall `hook-kit`
(`claude plugin uninstall hook-kit@claude-memory-graph`). `doctor` flags any leftovers.
Your logs move from `~/.claude/hook-kit` to `~/.claude/memory-graph/state` by themselves.

### The pane

`/graph-panel` opens a **Memory graph** pane beside the conversation:

- **Injected** — the full text of everything memory put in front of the model this
  session (the start-up summary, per-prompt memories, end-of-turn asks), then each gate
  decision with its scores, including the silent ones;
- **State** — project, prompt counts, uncaptured turns, digs this turn, context size,
  and the last error if the Python side failed;
- **Activity** — each memory-graph tool call with its input and output.

Memory-graph tool calls also draw as one dim line each in the transcript; their output
still reaches the model.

### Settings (`/config`)

| Setting | Values | |
|---|---|---|
| **Memory graph pane** | `auto` (default) · `manual` · `off` | `auto` opens the pane on the first graph tool call; `manual` only via `/graph-panel`; `off` drops the pane and shows graph tool calls in the transcript as normal. Memory runs either way. |
| **Periodic graph review** | off (default) · on | every few days, ends one turn asking for a graph tidy-up (over-long names, orphans, missing links) |
| **Answer questions from memory** | on (default) · off | a question in a prompt that the graph fully understands is run, and its answer added as memory |
| **Questions answered per prompt** | `2` (default) | how many questions in one prompt are tried |
| **Rows per answer** | `8` (default) | rows added per answer; the rest are counted, with a pointer to `memory_ask` |
| **Answer strictness** | `0.8` (default), 0.5–1 | share of the question that must match the graph; lower answers more, and risks answering the wrong question |
| **Memory server** | `http://127.0.0.1:8848` (default) · `https://…` | the default is this machine's own server: one graph for every chat, started automatically at session start; an address uses your hosted memory ([docs/REMOTE.md](docs/REMOTE.md)). Give the address without `/mcp`. |
| **Memory server token** | secret | a hosted server's `MEMORY_GRAPH_TOKEN`, kept in secure storage; empty for this machine's own |
| **Memory lookups with a server** | `server` (default) · `local copy` | hosted servers only. `server`: recall and question answers run on the server, and this device never downloads the graph; `local copy`: download it and look it up here |

Thresholds live in `~/.claude/memory-graph/gate.json` — see the tuning table in
[docs/HANDBOOK.md](docs/HANDBOOK.md). Set `MEMORY_GRAPH_PATH` to move the store
(default `~/.claude/memory-graph/store`).

### One memory everywhere (server mode)

Host the memory on a server and every Claude Code machine you log in to, plus claude.ai
and the phone and desktop apps, reads from and writes to the same memory, with no
laptop involved. `deploy/` has a Docker Compose setup with automatic HTTPS. Then point
each machine at it:

```sh
claude plugin install memory-graph@claude-memory-graph --scope user \
    --config server=https://memory.example.com --config server_token=<token>
```

and add `https://memory.example.com/mcp` as a custom connector in claude.ai; you sign in
with your server password. The server's home page shows anyone you give the link to how to add it to their own Claude. `claude-memory-graph share <project>` exports one project for a colleague to connect to and question, read-only, while you're away. Both are covered in
**[docs/REMOTE.md](docs/REMOTE.md)**.

### MCP server only (no ambient memory)

```sh
uv tool install git+https://github.com/StuCM/claude-memory-graph
claude mcp add --scope user memory-graph -- claude-memory-graph
```

For clients other than Claude Code: the tools work, but nothing injects or captures
by itself.

## The workflow

1. **During every session**, Claude keeps a running context file in `~/.claude/context/` (decisions, problems solved, preferences, codebase orientation and dig findings — a handoff log any LLM can pick up; graph-worthy points are written as *structured entries* that distill promotes directly instead of re-deriving).
2. **Distill happens by itself**: every new session's server starts by mechanically promoting structured entries into the graph (no LLM, idempotent, refuses anything questionable to a residue report; `MEMORY_GRAPH_AUTO_DISTILL=0` to disable). A file that left no residue and has been untouched for `DISTILL_AFTER_DAYS` (default 2 — see `~/.claude/memory-graph/gate.json`) is finished, so that run also marks and archives it; mtime is what keeps a live session's own log out of reach. A file still active past that window is one the mechanical lane refused, and the Stop hook blocks once per session asking for a distill run. **`/memory-graph:distill`** is for the residue — narrative bullets, near-duplicates, ontology extensions — and archives clean files to `~/.claude/context/archive/` (never deleted). Also available on demand as the `memory_distill` MCP tool and the `claude-memory-graph distill` CLI.
3. **Recall** happens naturally: Claude calls `memory_recall`/`memory_query` when past context is relevant, traversing links between projects, decisions, gotchas, and people.

## MCP tools

| Tool | Purpose |
|------|---------|
| `memory_store_resource` | Create/update a typed resource (Person, Project, Company, Task, Technology, Decision, Pattern). Upserts by model+name; any camelCase properties accepted. |
| `memory_store_concept` | Create a shared concept node (Skill, Concept, Constraint, Preference). |
| `memory_link` / `memory_unlink` | Cross-graph relationships. Unknown relations error with the valid list; pass `new_relation_description` to extend the ontology when nothing fits. Links are bi-temporal: single-valued relations (employedBy, assignedTo) auto-close a conflicting earlier edge (`worldChange`) instead of keeping two current facts, and unlink *closes* by default (`worldChange`/`correction`) — `mode: remove` for hard delete. Recall shows only currently-valid edges; history stays queryable. |
| `memory_rename` | Rename a resource or concept **in place**, preserving every link. The only safe way to shorten an over-long name — `memory_store_resource` upserts by name, so storing a shorter one creates a second, linkless node and leaves the original behind. |
| `memory_ask` | A plain-English question, answered with one composed query and no LLM: "which decisions affect quartz?", "how many patterns are there?", "what do we know about varnish?". Falls back to the nearest neighbourhood or search when it can't answer exactly. |
| `memory_recall` | A resource, its properties, and linked resources — depth 1 or 2 (multi-hop via shared nodes). |
| `memory_forget` | Soft-delete (invalidated, kept for provenance, hidden from retrieval). |
| `memory_query` | Raw SPARQL (prefixes `rdf`, `rdfs`, `xsd`, `mem` pre-loaded). |
| `memory_reflect` | Graph overview: counts, available relations, recent additions, mechanical link-gap candidates. |
| `memory_distill` | Mechanical promotion of structured context entries (no LLM): parse → fold → apply, refusing anything questionable to a residue report. In-session equivalent of the `distill` CLI. |

## Terminal use (read-only)

```sh
claude-memory-graph recall Person Stuart --depth 2
claude-memory-graph reflect
claude-memory-graph query 'SELECT ?name WHERE { GRAPH ?g { ?n rdf:type mem:Project ; mem:name ?name } }'
claude-memory-graph chain varnish tile cache --depth 2   # best-matching nodes, then each hop's best edges
```

Recall and `chain` follow at most five edges onwards from each hop, the ones that match the focus
best. A hop with five or fewer is followed whole, because a lone generic edge is often the only way on.

Writes are deliberately MCP-only: a running server holds the graph in memory and saves after each mutation, so terminal writes would be overwritten by the next in-session save.

## Plugin evals

`evals/` holds cases for `claude plugin eval`. Each builds a tiny `mini-ledger` repository and a seeded throwaway graph, then checks one behaviour that could regress unnoticed. The report scores each case with the plugin against a no-plugin baseline.

| case | checks |
|---|---|
| `recall-answers-from-graph` | a why question whose answer lives only in the graph is answered with the recorded rationale |
| `pointer-names-the-gotcha` | a prompt describing a recorded symptom injects that gotcha, and no more than two nodes |
| `pointer-silent-on-unrelated` | a vague prompt ("could we do all the fixes") injects nothing from the graph. **Known failing**: the answers planner (`gate/recall.py`) injects 8 generic Patterns (`kind: answer, rows: 9`), fix is task 163. Skipped by default, run with `evals/run.sh --all` |
| `researcher-names-from-graph` | memory-researcher cites the seeded decision and names no node that does not exist |

```bash
UV_LINK_MODE=copy uv sync   # the runner refuses a plugin tree with hard-linked files
evals/run.sh
```

A suite run costs roughly $3-5 (three runs per case, both arms). Cases that run `git` need Claude Code's sandbox (`bubblewrap` and `socat` on Linux).

A run never touches your real graph or server. Each run gets a temporary HOME holding a seeded store, the MCP tools are answered by the mocks in `evals/mocks/`, and `EVAL_MEMORY_GRAPH_LOCAL` (set by every case) makes the hooks send `hookrun` no server URL, so nothing contacts, starts or syncs with one.

Not covered: `memory_distill`. The mod answers it in-process, which the eval harness cannot offer or grade; the real promotion is covered by `tests/test_distill.py`. Known gap: the session-start prime is not bounded, because its log has no node names and its text is not in the trace.

## Is it worth it?

Claude Code has its own memory (`CLAUDE.md`, and per-repo auto memory). To see whether
the graph answers questions that doesn't, run your own questions through both:
`claude-memory-graph compare my-questions.toml`. See **[docs/COMPARE.md](docs/COMPARE.md)**.

## Running, debugging, tuning

**[docs/HANDBOOK.md](docs/HANDBOOK.md)** is the operator's guide: what each subsystem is
doing at runtime (with the code and log locations to dig into), the terminology with
examples, setup verification steps, the symptom→knob tuning table, how to prompt so
retrieval works with you, and the command cadence.

## Design notes

Each resource instance lives in its own named graph (`…/graph/resource/<uuid>`); cross-links live in a dedicated links graph; shared concepts in a concepts graph; the ontology (including LLM-added relations) in a schema graph. See `claude_memory_graph/base.ttl` for the base ontology.

One server process holds the graph, and every chat talks to it over HTTP: Claude Code's MCP connection, the prompt gate (`/api/hook`) and distill (`/api/distill`). By default it is this machine's own, on 127.0.0.1:8848, started in the background at the first session start and kept running for later chats; a plugin update replaces it at the next session start. A systemd user service can own it instead (`deploy/systemd/memory-graph.service`). If it isn't answering, the gate reads the graph from disk, so recall keeps working. Point the plugin at a hosted server instead and the same connections go there ([docs/REMOTE.md](docs/REMOTE.md)). `memory_distill` is always answered on the machine that holds the context logs: the plugin reads them and sends them to the server, which promotes them. The graph is persisted as NQuads after every write. (`claude-memory-graph` with no arguments still runs a stdio server, for an MCP client configured by hand.)

The design docs are in [docs/](docs/index.md), also buildable as a site:
`cd docs-site && npm ci && npm run dev`.
