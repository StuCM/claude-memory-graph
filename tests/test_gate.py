import json
import os
import time

import pytest

import claude_memory_graph.hookcore.state as kit_state
from claude_memory_graph.gate import runtime
from claude_memory_graph.gate.nudge import ContextCounterExtension
from claude_memory_graph.gate.recall import RecallExtension, _bigrams, _score
from claude_memory_graph.hookcore import HookContext, state_home, terms, terms_pos
from claude_memory_graph.store import MemoryStore


@pytest.fixture(autouse=True)
def kit_home(tmp_path, monkeypatch):
    """Isolated hook-kit home (state, injections.jsonl, errors.log) and an
    empty session-log dir — otherwise the log-recall layer reads the real
    ~/.claude/context/ files and leaks them into every gate test."""
    monkeypatch.setenv(kit_state.STATE_HOME_ENV, str(tmp_path / "kit"))
    monkeypatch.setenv("CLAUDE_CONTEXT_DIR", str(tmp_path / "empty-context"))
    return tmp_path / "kit"


@pytest.fixture
def graph(tmp_path, monkeypatch):
    """Seeded store; the gate reads via MEMORY_GRAPH_PATH."""
    store_dir = tmp_path / "store"
    monkeypatch.setenv("MEMORY_GRAPH_PATH", str(store_dir))
    store = MemoryStore.open_or_create(store_dir)
    store.create_resource("Decision", {
        "name": "Use pyoxigraph over rdflib",
        "rationale": "native quad store beats rdflib for named graphs",
    })
    store.create_resource("Person", {"name": "Stuart Marshall", "role": "developer"})
    store.save()
    return store


def prompt_ctx(prompt, state=None, project="", event="UserPromptSubmit", core=None):
    """A HookContext the way the dispatcher would build it."""
    core = core if core is not None else {}
    core.setdefault("project", project)
    return HookContext(
        event=event,
        payload={"prompt": prompt, "cwd": f"/home/user/{project}" if project else ""},
        core=core,
        state=state if state is not None else {},
    )


# ================= recall scoring =================

def _doc():
    return {"name": "charcoal", "desc": "dc03 harness",
            "name_terms": {"charcoal"}, "terms": {"dc03", "harness"}}

def test_generic_prompt_stays_silent():
    idf = {"dc03": 4.0, "harness": 3.0}
    assert _score(set(terms("thanks, run the tests")), _doc(), idf) == 0.0

def test_specific_prompt_scores():
    idf = {"dc03": 4.0, "harness": 3.0}
    score = _score(set(terms("fix the dc03 harness")), _doc(), idf)
    assert score >= runtime.config()["ABS_MIN"]

def test_phrase_needs_original_adjacency():
    """'memory graph' is a phrase; 'memory of the whole graph' is not —
    stopword-stripping must not manufacture adjacency."""
    assert ("memory", "graph") in _bigrams(terms_pos("the memory graph"))
    assert ("memory", "graph") not in _bigrams(terms_pos("memory of the whole graph"))

def test_config_file_overrides_defaults(monkeypatch, tmp_path):
    cfg_file = tmp_path / "gate.json"
    cfg_file.write_text('{"N_TURNS": 1, "ABS_MIN": 99}')
    monkeypatch.setattr(runtime, "_CONFIG_PATH", cfg_file)
    monkeypatch.setattr(runtime, "_config", None)  # drop the cache
    assert runtime.config()["N_TURNS"] == 1
    assert runtime.config()["ABS_MIN"] == 99
    assert runtime.config()["MARGIN"] == 1.5  # untouched keys keep defaults


def test_long_descriptive_prompt_does_not_drown_its_question():
    """A prompt is rarely one question — a memory relevant to ONE sentence
    of a long descriptive prompt must fire. Whole-prompt coverage used to
    halve the score into silence."""
    from claude_memory_graph.gate.recall import query_views, score_views
    idf = {"pyoxigraph": 4.0, "rdflib": 4.0, "quad": 3.0}
    doc = {"name": "Use pyoxigraph over rdflib",
           "name_terms": {"pyoxigraph", "rdflib"},
           "terms": {"pyoxigraph", "rdflib", "quad", "store"},
           "name_bigrams": set(), "bigrams": set()}
    noise = ("The deployment pipeline keeps timing out on the staging box and the "
             "worker pods restart during migrations while the cache warms slowly. ")
    prompt = noise * 3 + "Why did we pick pyoxigraph over rdflib for the quad store?"
    views = query_views(prompt)
    assert len(views) > 1  # whole prompt + sentence segments
    segmented = score_views(views, doc, idf)
    whole_only = score_views(views[:1], doc, idf)
    assert segmented > whole_only  # the embedded question's view wins
    assert segmented >= runtime.config()["ABS_MIN"]


# ================= recall extension =================

def recall_on(prompt, state=None, project=""):
    return RecallExtension().on_user_prompt_submit(prompt_ctx(prompt, state, project))

def test_gate_fires_on_distinct_entity(graph):
    out = recall_on("remind me about pyoxigraph vs rdflib quad store")
    assert out is not None and "Use pyoxigraph over rdflib" in out

def test_gate_silent_on_generic_prompt(graph):
    assert recall_on("run the linter again") is None

def test_gate_indexes_rationale_not_just_description(graph):
    # the Decision has no 'description' property — rationale must still match
    assert recall_on("something about named graphs and the quad store rdflib pyoxigraph") is not None

def test_session_memo_prevents_reinjection(graph):
    state = {}  # same extension state across prompts, as the dispatcher persists it
    assert recall_on("pyoxigraph rdflib quad store", state) is not None
    assert recall_on("pyoxigraph rdflib quad store", state) is None  # memo hit

def test_two_strong_memories_both_inject(graph):
    """Regression for the logged false negative: two near-tied STRONG matches
    are both relevant — the old margin rule read them as noise and went silent."""
    graph.create_resource("Technology", {
        "name": "pyoxigraph",
        "role": "rdflib alternative, quad store bindings",
    })
    graph.save()
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None
    assert "Use pyoxigraph over rdflib" in out and "Technology 'pyoxigraph'" in out

def test_injection_carries_neighbourhood_links(graph):
    graph.create_resource("Project", {"name": "claude-memory-graph"})
    _, decision_iri = graph.find_resource("Decision", "Use pyoxigraph over rdflib")
    _, project_iri = graph.find_resource("Project", "claude-memory-graph")
    graph.create_link(decision_iri, project_iri, "affects", {})
    graph.save()
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None and "affects→ Project 'claude-memory-graph'" in out


@pytest.fixture
def full_style(monkeypatch):
    """The older injection format: content plus a literal recall call per memory."""
    monkeypatch.setattr(runtime, "_config", {**runtime._DEFAULTS, "INJECT_STYLE": "full"})


def test_pointer_style_nominates_and_hands_over_the_decision(graph):
    """The default: one line per memory with why it matched, then one line
    handing the judgment to the model (recall, ask, delegate or ignore)."""
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None
    bullet = next(l for l in out.splitlines() if l.startswith("- Decision"))
    assert "'Use pyoxigraph over rdflib'" in bullet and "matched: " in bullet
    matched = bullet.split("matched: ")[1].split(", ")
    assert matched and set(matched) <= {"pyoxigraph", "rdflib", "quad", "store"}
    assert "memory-researcher" in out and "Otherwise ignore it" in out
    assert "next: memory_recall" not in out


def test_link_peek_reports_untraversed_link_count(graph, full_style):
    """The peek shows 3 links; when the winner has more, it must say how many
    were withheld, so the neighbourhood is not mistaken for complete."""
    _, decision = graph.find_resource("Decision", "Use pyoxigraph over rdflib")
    for i in range(5):
        _, other = graph.create_resource("Pattern", {"name": f"pattern-{i}"})
        graph.create_link(decision, other, "relatesTo", {})
    graph.save()
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None and "+2 more" in out  # 5 links, 3 shown


def test_injection_always_offers_the_next_traversal_call(graph, full_style):
    """The point of an injection is to open the graph, not to answer from it.
    Whatever the winner's link count, the block must frame itself as an entry
    point and hand over the literal recall call — the old '+N more, recall to
    traverse' tail only fired for nodes with >3 links (24.5% of the graph)."""
    _, decision = graph.find_resource("Decision", "Use pyoxigraph over rdflib")
    _, other = graph.create_resource("Pattern", {"name": "solo-neighbour"})
    graph.create_link(decision, other, "relatesTo", {})  # 1 link: no '+N more'
    graph.save()
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None
    assert "+" not in out.split("next:")[0].split("(")[-1]  # nothing withheld
    assert "doors, not answers" in out
    assert 'next: memory_recall(model="Decision", ' in out
    assert 'name="Use pyoxigraph over rdflib", depth=2, focus=' in out


def test_every_injected_node_gets_its_own_traversal_call(graph, monkeypatch, tmp_path,
                                                        full_style):
    """TOP_N is 2, and the traverse line used to name only the top node — the
    second memory arrived with no handle to open it. One call per node.
    A wide MARGIN keeps both scorers in the group so two really do inject."""
    cfg = tmp_path / "gate.json"
    cfg.write_text('{"MARGIN": 6.0, "INJECT_STYLE": "full"}')
    monkeypatch.setattr(runtime, "_CONFIG_PATH", cfg)
    monkeypatch.setattr(runtime, "_config", None)
    graph.create_resource("Pattern", {
        "name": "pyoxigraph rdflib quad store trap",
        "description": "named graph quad store gotcha",
    })
    graph.save()
    out = recall_on("pyoxigraph rdflib quad store")
    assert out is not None
    bullets = [l for l in out.splitlines() if l.startswith("- ")]
    nexts = [l for l in out.splitlines() if l.strip().startswith("next: memory_recall(")]
    assert len(bullets) == 2, out
    assert len(nexts) == 2, out
    # each call names its own bullet, not the top one twice
    assert 'name="pyoxigraph rdflib quad store trap"' in out
    assert 'name="Use pyoxigraph over rdflib"' in out

def test_two_concept_prompt_prefers_memory_covering_both_no_cwd(graph):
    """'arches and the memory graph' must pick the memory that knows BOTH
    concepts — via phrase + coverage evidence, with no cwd relied on."""
    graph.create_resource("Project", {
        "name": "claude-memory-graph",
        "description": "arches inspired memory graph for claude",
    })
    graph.create_resource("Pattern", {
        "name": "arches quartz post_save gotcha",
        "description": "arches graph restore recreates rows, arches signal quirk",
    })
    graph.save()
    out = recall_on("what did we decide about arches and the memory graph?")
    assert out is not None and "claude-memory-graph" in out
    assert "quartz" not in out

def test_project_proximity_outranks_other_projects_lexical_match(graph):
    """Regression for the live false positive: 'arches' typed inside the
    memory-graph project injected another project's arches gotcha. A memory
    linked to the CURRENT project must outrank an equally-matching one from
    elsewhere — and shed it from the injection."""
    graph.create_resource("Project", {"name": "claude-memory-graph"})
    graph.create_resource("Pattern", {
        "name": "arches inspired design",
        "description": "arches heritage platform shapes the graph model",
    })
    graph.create_resource("Pattern", {
        "name": "arches quartz gotcha",
        "description": "arches heritage platform post_save quirk elsewhere",
    })
    _, project = graph.find_resource("Project", "claude-memory-graph")
    _, design = graph.find_resource("Pattern", "arches inspired design")
    graph.create_link(design, project, "appliesTo", {})
    graph.save()
    out = recall_on("tell me about the arches heritage platform design",
                    project="claude-memory-graph")
    assert out is not None and "arches inspired design" in out
    assert "arches quartz gotcha" not in out

def test_no_project_node_means_no_boost(graph):
    out = recall_on("pyoxigraph rdflib quad store", project="unknown-dir")
    assert out is not None  # prior absent, gate unaffected

def test_decisions_logged(graph):
    recall_on("pyoxigraph rdflib quad store")
    lines = (state_home() / "injections.jsonl").read_text().strip().splitlines()
    assert any(json.loads(line)["fired"] for line in lines)


# ================= recall auto-prime (SessionStart) =================

def test_auto_prime_on_known_project(graph):
    graph.create_resource("Project", {"name": "claude-memory-graph", "status": "active"})
    graph.save()
    ctx = prompt_ctx("", event="SessionStart", project="claude-memory-graph")
    out = RecallExtension().on_session_start(ctx)
    assert out is not None and "claude-memory-graph" in out
    assert ctx.state["primed"] is True
    assert RecallExtension().on_session_start(ctx) is None  # primes once

def test_auto_prime_silent_for_unknown_project(graph):
    ctx = prompt_ctx("", event="SessionStart", project="never-heard-of-it")
    assert RecallExtension().on_session_start(ctx) is None


# ================= miss detector: explicit-recall log =================

def tool_ctx(tool_name, tool_input, tool_response, session="s1"):
    return HookContext(
        event="PostToolUse",
        payload={"tool_name": tool_name, "tool_input": tool_input,
                 "tool_response": tool_response},
        core={"session_id": session, "project": "quartz"},
        state={},
    )


def _recall_log():
    path = state_home() / "explicit-recalls.jsonl"
    return [json.loads(line) for line in path.read_text().strip().splitlines()]


def test_explicit_recall_logged_with_target():
    out = RecallExtension().on_post_tool_use(tool_ctx(
        "mcp__memory-graph__memory_recall",
        {"model": "Decision", "name": "Use pyoxigraph over rdflib", "depth": 2},
        "Decision 'Use pyoxigraph over rdflib' — rationale: ...",
    ))
    assert out is None  # telemetry only, never injects
    entry = _recall_log()[-1]
    assert entry["tool"] == "memory_recall"
    assert entry["target"] == "Decision/Use pyoxigraph over rdflib"
    assert entry["found"] is True
    assert entry["session"] == "s1"


def test_explicit_recall_not_found_flagged():
    RecallExtension().on_post_tool_use(tool_ctx(
        "mcp__memory-graph__memory_recall",
        {"model": "Decision", "name": "nonexistent"},
        "Error: Decision 'nonexistent' not found",
    ))
    assert _recall_log()[-1]["found"] is False


def test_query_tool_logs_sparql():
    RecallExtension().on_post_tool_use(tool_ctx(
        "mcp__memory-graph__memory_query",
        {"sparql": "SELECT ?n WHERE { GRAPH ?g { ?n rdf:type mem:Decision } }"},
        '[{"n": "mem:resource/abc"}]',
    ))
    entry = _recall_log()[-1]
    assert entry["tool"] == "memory_query" and entry["sparql"].startswith("SELECT")


def test_non_memory_tools_ignored(kit_home):
    RecallExtension().on_post_tool_use(tool_ctx("Edit", {"file_path": "x"}, "ok"))
    assert not (state_home() / "explicit-recalls.jsonl").exists()


# ================= miss detector: the join =================

from claude_memory_graph.gate import misses as misses_mod
from claude_memory_graph.hookcore import append_jsonl


def _seed_logs(entries_decisions, entries_recalls):
    for e in entries_decisions:
        append_jsonl("injections.jsonl", dict(e))
    for e in entries_recalls:
        append_jsonl("explicit-recalls.jsonl", dict(e))


def _with_ts(entry, ts):
    # append_jsonl stamps now(); rewrite files with controlled timestamps instead
    return {**entry, "ts": ts}


def _write_jsonl(name, entries):
    path = state_home() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")


def test_silence_then_found_recall_is_a_miss():
    _write_jsonl("injections.jsonl", [_with_ts(
        {"fired": False, "top": 2.7, "rest": 1.1, "top_node": "Save after every mutation",
         "session": "s1", "terms": ["save", "mutation"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [_with_ts(
        {"session": "s1", "tool": "memory_recall",
         "target": "Decision/Save after every mutation", "found": True}, 1060)])
    result = misses_mod.analyse()
    assert len(result["misses"]) == 1 and not result["gaps"]
    out = misses_mod.report()
    assert "MISS" in out and "2.7" in out and "Save after every mutation" in out
    assert "threshold miss" in out  # 2.7 is within 70% of ABS_MIN 3.0


def test_low_score_miss_classified_as_vocabulary():
    _write_jsonl("injections.jsonl", [_with_ts(
        {"fired": False, "top": 0.4, "top_node": "x", "session": "s1", "terms": ["lock"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [_with_ts(
        {"session": "s1", "tool": "memory_recall",
         "target": "Pattern/RocksDB exclusive lock", "found": True}, 1030)])
    assert "vocabulary miss" in misses_mod.report()


def test_recall_after_fired_injection_is_not_a_miss():
    _write_jsonl("injections.jsonl", [_with_ts(
        {"fired": True, "top": 6.0, "session": "s1",
         "nodes": ["Use pyoxigraph over rdflib"], "terms": ["pyoxigraph"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [_with_ts(
        {"session": "s1", "tool": "memory_recall",
         "target": "Decision/Use pyoxigraph over rdflib", "found": True}, 1030)])
    result = misses_mod.analyse()
    assert not result["misses"] and not result["gaps"]


def test_not_found_recall_is_a_capture_gap_not_a_miss():
    _write_jsonl("injections.jsonl", [_with_ts(
        {"fired": False, "top": 0.0, "top_node": "", "session": "s1", "terms": ["deploy"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [_with_ts(
        {"session": "s1", "tool": "memory_recall",
         "target": "Decision/deploy pipeline choice", "found": False}, 1030)])
    result = misses_mod.analyse()
    assert not result["misses"] and len(result["gaps"]) == 1
    assert "CAPTURE GAP" in misses_mod.report()


def test_recall_outside_window_or_session_not_joined():
    _write_jsonl("injections.jsonl", [
        _with_ts({"fired": False, "top": 2.7, "top_node": "n", "session": "s1",
                  "terms": ["x"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [
        _with_ts({"session": "s1", "tool": "memory_recall", "target": "M/n",
                  "found": True}, 1000 + misses_mod.WINDOW_SECONDS + 60),
        _with_ts({"session": "OTHER", "tool": "memory_recall", "target": "M/n",
                  "found": True}, 1030),
    ])
    result = misses_mod.analyse()
    assert not result["misses"] and not result["gaps"]


# ================= nudge extension =================

@pytest.fixture
def context_dir(tmp_path, monkeypatch):
    d = tmp_path / "context"
    d.mkdir()
    monkeypatch.setenv("CLAUDE_CONTEXT_DIR", str(d))
    return d


def stop_ctx(state, core, project="proj", active=False):
    """The HookContext a Stop dispatch would build; active simulates
    stop_hook_active (this stop already follows a block)."""
    core.setdefault("project", project)
    return HookContext(
        event="Stop",
        payload={"stop_hook_active": True} if active else {},
        core=core,
        state=state,
    )

def nudge_seq(prompts, state, core, project="proj"):
    """Simulate the dispatcher's turn loop: each prompt advances the core
    significant count (only significant prompts do), then the turn ends and
    the Stop hook runs. Returns the on_stop result per turn."""
    ext = ContextCounterExtension()
    results = []
    for p in prompts:
        if terms(p):
            core["significant_prompt_count"] = core.get("significant_prompt_count", 0) + 1
        results.append(ext.on_stop(stop_ctx(state, core, project)))
    return results

def test_nudge_blocks_stop_on_third_significant_turn(context_dir):
    state, core = {}, {}
    results = nudge_seq([
        "design the dc03 harness merge",
        "fix the csv export path bug",
        "add the print view route",   # 3rd significant -> block this stop
    ], state, core)
    assert results[0] is None and results[1] is None
    assert results[2] is not None

def test_nudge_repeats_until_write_observed(context_dir):
    """The cadence is keyed to writes, not to our own nagging: an ignored
    block doesn't buy N quiet turns — every following Stop blocks too,
    until a context-file write resets the baseline."""
    state, core = {}, {}
    results = nudge_seq([
        "alpha beta gamma", "delta epsilon", "zeta eta",  # fires on 3rd
        "theta iota",                                      # still unwritten -> fires again
        "thanks",                                          # trivial turn, still unwritten -> fires
    ], state, core)
    assert results[2] is not None and results[3] is not None and results[4] is not None
    (context_dir / "proj__2026-07-05_10-00.md").write_text("---\ndistilled: false\n---\n")
    results = nudge_seq(["kappa lambda"], state, core)     # write observed -> quiet
    assert results == [None]
    results = nudge_seq(["mu nu", "xi omicron"], state, core)
    assert results == [None, None]                          # 2 past the write: not yet overdue

def test_nudge_never_chains_blocks(context_dir):
    """A stop that already follows a block (stop_hook_active) passes through,
    even in a state where the cadence check alone would fire."""
    ext = ContextCounterExtension()
    core = {"significant_prompt_count": 5}
    assert ext.on_stop(stop_ctx({}, dict(core), active=False)) is not None  # would fire
    assert ext.on_stop(stop_ctx({}, dict(core), active=True)) is None       # guard wins

def test_block_names_exact_path_and_carries_format(context_dir):
    """The reason must be self-contained: it fires when the session-start
    protocol has decayed, so it names the file and the entry format inline."""
    state, core = {}, {}
    results = nudge_seq(["alpha beta", "gamma delta", "epsilon zeta"], state, core)
    out = results[2]
    assert str(context_dir) in out and "proj__" in out  # exact path
    assert "[HH:MM]" in out                              # format inline
    assert "context protocol" not in out                 # no dangling reference

def test_hook_stamps_missing_file_without_crediting_a_write(context_dir):
    """No context file -> the hook creates it (frontmatter + header) so the
    artifact exists and the block points somewhere concrete — but the stamp
    must not count as a model write: the next stop still blocks."""
    state, core = {}, {}
    results = nudge_seq(["alpha beta", "gamma delta", "epsilon zeta"], state, core)
    assert results[2] is not None
    files = list(context_dir.glob("proj__*.md"))
    assert len(files) == 1
    head = files[0].read_text()
    assert "distilled: false" in head and "## Key Points" in head
    # stamp isn't a write: the very next stop still blocks
    assert nudge_seq(["eta theta"], state, core)[0] is not None
    assert len(list(context_dir.glob("proj__*.md"))) == 1  # and no re-stamp
    # a real append (mtime moves) is what resets
    files[0].write_text(head + "- [10:00] Decision: alpha over beta\n")
    assert nudge_seq(["iota kappa"], state, core)[0] is None

def test_existing_file_is_pointed_at_not_duplicated(context_dir):
    existing = context_dir / "proj__2026-07-01_09-00.md"
    existing.write_text("---\ndistilled: false\n---\n")
    state, core = {}, {}
    nudge_seq(["alpha beta"], state, core)  # first stop observes the file
    results = nudge_seq(["gamma delta", "epsilon zeta", "eta theta"], state, core)
    out = results[-1]
    assert out is not None and str(existing) in out
    assert len(list(context_dir.glob("proj__*.md"))) == 1  # no second file

def test_context_write_resets_cadence(context_dir):
    """A model that just updated the log isn't overdue — an observed mtime
    change resets the counter baseline."""
    state, core = {}, {}
    nudge_seq(["alpha beta", "gamma delta"], state, core)          # 2 significant
    (context_dir / "proj__2026-07-05_10-00.md").write_text("---\ndistilled: false\n---\n")
    results = nudge_seq(["epsilon zeta"], state, core)             # write observed -> reset
    assert results == [None]
    results = nudge_seq(["eta theta", "iota kappa", "lambda mu"], state, core)
    assert results[-1] is not None  # 3 significant past the write -> nudge again

def dig_call(ext, state, core, tool="Grep", command=""):
    payload = {"tool_name": tool}
    if command:
        payload["tool_input"] = {"command": command}
    return ext.on_post_tool_use(HookContext(
        event="PostToolUse", payload=payload, core=core, state=state))

def test_dig_turn_blocks_stop_with_trace_ask(context_dir):
    """A turn that crossed DIG_THRESHOLD file-inspection calls gets a Stop
    block asking for a trace entry — even when the cadence isn't overdue."""
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 1, "significant_prompt_count": 1, "project": "proj"}
    for _ in range(8):
        assert dig_call(ext, state, core) is None  # counting is silent
    out = ext.on_stop(stop_ctx(state, core))
    assert out is not None and "trace" in out
    assert "significant exchanges" not in out  # cadence quiet at 1 prompt

def test_light_inspection_stays_silent(context_dir):
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 1, "significant_prompt_count": 1, "project": "proj"}
    for _ in range(3):
        dig_call(ext, state, core)
    assert ext.on_stop(stop_ctx(state, core)) is None

def test_dig_counter_resets_each_turn(context_dir):
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 1, "significant_prompt_count": 1, "project": "proj"}
    for _ in range(5):
        dig_call(ext, state, core)
    core["prompt_count"] = 2  # new turn: earlier calls don't accumulate
    for _ in range(5):
        dig_call(ext, state, core)
    assert ext.on_stop(stop_ctx(state, core)) is None

def test_bash_counts_only_search_shaped_commands(context_dir):
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 1, "significant_prompt_count": 1, "project": "proj"}
    for _ in range(8):
        dig_call(ext, state, core, tool="Bash", command="uv run pytest -q")
    assert ext.on_stop(stop_ctx(state, core)) is None  # builds aren't digs
    for _ in range(8):
        dig_call(ext, state, core, tool="Bash", command="rg -n 'written_at' src/")
    assert ext.on_stop(stop_ctx(state, core)) is not None

def test_dig_and_cadence_reasons_combine(context_dir):
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 5, "significant_prompt_count": 5, "project": "proj"}
    for _ in range(9):
        dig_call(ext, state, core)
    out = ext.on_stop(stop_ctx(state, core))
    assert out is not None
    assert "significant exchanges" in out and "trace" in out

def test_context_write_clears_dig_ask_too(context_dir):
    """An observed write during the dig turn is trusted to carry the finding."""
    ext = ContextCounterExtension()
    state = {}
    core = {"prompt_count": 1, "significant_prompt_count": 1, "project": "proj"}
    for _ in range(9):
        dig_call(ext, state, core)
    (context_dir / "proj__2026-07-06_15-00.md").write_text("---\ndistilled: false\n---\n")
    assert ext.on_stop(stop_ctx(state, core)) is None

def test_precompact_steers_the_summary_and_names_the_file(context_dir):
    """No model turn exists before compaction — PreCompact steers the
    SUMMARY (what must be carried forward) rather than asking for writes."""
    out = ContextCounterExtension().on_pre_compact(
        prompt_ctx("", event="PreCompact", project="proj"))
    assert out is not None and "summary MUST carry forward" in out
    assert str(context_dir) in out                       # self-contained path
    assert list(context_dir.glob("proj__*.md"))          # stamped if missing

def test_pressure_escalates_cadence(context_dir):
    """Near the window limit, one uncaptured exchange is enough to block —
    compaction is close and PreCompact can only steer, not trigger writes."""
    ext = ContextCounterExtension()
    core = {"significant_prompt_count": 1, "context_tokens": 150_000}
    assert ext.on_stop(stop_ctx({}, dict(core))) is not None
    calm = {"significant_prompt_count": 1, "context_tokens": 50_000}
    assert ext.on_stop(stop_ctx({}, calm)) is None

def test_session_end_suggests_distill(context_dir):
    for i in range(3):
        (context_dir / f"p__2026-07-0{i + 1}_10-00.md").write_text("---\ndistilled: false\n---\n")
    out = ContextCounterExtension().on_session_end(prompt_ctx("", event="SessionEnd"))
    assert out is not None and "distill" in out

def test_session_end_quiet_when_distilled(context_dir):
    (context_dir / "p__2026-07-01_10-00.md").write_text("---\ndistilled: true\n---\n")
    assert ContextCounterExtension().on_session_end(prompt_ctx("", event="SessionEnd")) is None


def _stale_context_file(directory, name="proj__2026-01-01_00-00.md",
                        distilled="false", days=5):
    path = directory / name
    path.write_text(f"---\ncreated: 2026-01-01T00:00\ndistilled: {distilled}\n"
                    f"summary: \"s\"\n---\n\n## Key Points\n\n- [00:00] Problem: x\n")
    old = time.time() - days * 86400
    os.utime(path, (old, old))
    return path

def test_stale_undistilled_file_blocks_stop_once(context_dir):
    """A file past the auto-distill window that is STILL active is one the
    mechanical lane refused — only a model turn can move it, so the Stop
    block asks for one. Once per session: nagging further taxes every
    session that has chosen to let the file sit."""
    _stale_context_file(context_dir)
    ext = ContextCounterExtension()
    state, core = {}, {}
    first = ext.on_stop(stop_ctx(state, core))
    assert first is not None and "/memory-graph:distill" in first
    assert ext.on_stop(stop_ctx(state, core)) is None

def test_fresh_undistilled_file_does_not_nag(context_dir):
    _stale_context_file(context_dir, days=0)
    assert ContextCounterExtension().on_stop(stop_ctx({}, {})) is None

def test_stale_distilled_file_does_not_nag(context_dir):
    _stale_context_file(context_dir, distilled="true")
    assert ContextCounterExtension().on_stop(stop_ctx({}, {})) is None

def test_distill_nag_asks_for_a_batch_not_the_whole_backlog(context_dir):
    """A real context dir carries dozens of undistilled files; asking for all
    of them mid-turn derails the session. Oldest first, capped."""
    for i in range(7):
        _stale_context_file(context_dir, name=f"proj__2026-01-0{i + 1}_00-00.md",
                            days=30 - i)
    reason = ContextCounterExtension().on_stop(stop_ctx({}, {}))
    assert "proj__2026-01-01_00-00.md" in reason      # oldest is asked for
    assert "proj__2026-01-07_00-00.md" not in reason  # newest is not
    assert reason.count("proj__") == 3
    assert "7 are stale in total" in reason


def test_a_search_sharing_no_word_with_the_prompt_is_exploration_not_a_miss():
    """'approve run', then a long turn of the model's own searches: nothing in
    the prompt could have pointed at them."""
    _write_jsonl("injections.jsonl", [_with_ts(
        {"fired": False, "top": 12.7, "rest": 11.0, "top_node": "x", "session": "s1",
         "terms": ["approve", "run"]}, 1000)])
    _write_jsonl("explicit-recalls.jsonl", [
        _with_ts({"session": "s1", "tool": "memory_search", "target": "Send Papers uses radio buttons",
                  "found": True}, 1000 + 30 * i) for i in range(5)])
    result = misses_mod.analyse()
    assert not result["misses"] and result["exploration"] == 5
    assert "exploration (shared no word with the prompt, not graded): 5" in misses_mod.report()


def test_only_graph_layer_decisions_are_graded():
    """A session-log decision (kind: log) or a planner answer is another
    channel: its silence is not the graph gate's."""
    _write_jsonl("injections.jsonl", [
        _with_ts({"kind": "log", "fired": False, "top": 4.1, "session": "s1"}, 1000),
        _with_ts({"kind": "answer", "fired": False, "q": "which?", "session": "s1"}, 1001)])
    _write_jsonl("explicit-recalls.jsonl", [_with_ts(
        {"session": "s1", "tool": "memory_search", "target": "querysets shim", "found": True}, 1030)])
    result = misses_mod.analyse()
    assert not result["misses"] and result["decisions"] == 0


def test_a_clear_top_that_stayed_silent_is_not_called_a_threshold_miss():
    assert "lowering ABS_MIN" not in misses_mod._classify(218.55, 2.0)
    assert "silent despite a clear top" in misses_mod._classify(218.55, 2.0)


def test_recall_ignores_slash_only_and_notice_prompts(graph):
    question = "remind me about pyoxigraph vs rdflib quad store"
    assert recall_on(question) is not None
    assert recall_on("/pyoxigraph rdflib") is None
    assert recall_on(f"<side-sessions-event>{question}</side-sessions-event>") is None
