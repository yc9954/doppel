"""End to end on a fictional person, with no model and no Neo4j."""
import json, os, sys
from pathlib import Path
import pytest

FIX = Path(__file__).parent / "fixtures" / "mina"


def _has_relate():
    try:
        import relate  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.fixture(params=["sqlite"] + (["relate"] if _has_relate() else []))
def built(tmp_path, monkeypatch, request):
    monkeypatch.setenv("DOPPEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOPPEL_LLM", "none")
    monkeypatch.setenv("DOPPEL_BACKEND", request.param)
    from doppel import collect, config, extract, persona, scan
    from doppel.graph import open_graph
    from doppel.store import Store
    cfg = config.load()
    cfg.update(owner_name="Mina Park", owner_aliases=["mina"], roots=[str(FIX)], app_sources=False)
    config.save(cfg)
    manifest = scan.scan()
    store = Store()
    counts = collect.collect(store=store, manifest=manifest)
    graph = open_graph()
    out = extract.structure(store, graph)
    persona.save(graph)
    out["loaded"] = graph.load_evidence(store)
    return store, graph, counts, out


def test_source_text_is_stored_beside_the_graph(built):
    _, graph, counts, out = built
    if not hasattr(graph, "run"):
        pytest.skip("the SQLite home already keeps text and graph together")
    assert out["loaded"]["units"] == counts["units"] and out["loaded"]["links"] > 0
    assert graph.run("MATCH (:DoppelSource)-[:CONTAINS]->(u:DoppelUnit) RETURN count(u)")[0][0] == counts["units"]
    assert graph.run("MATCH (:Doppel)-[:EVIDENCED_BY]->(:DoppelUnit) RETURN count(*)")[0][0] == out["loaded"]["links"]


def test_collect_reads_and_redacts(built):
    store, _, counts, _ = built
    assert counts["units"] >= 12 and counts["redactions"] >= 1
    texts = [r["text"] for r in store.db.execute("SELECT text FROM units")]
    assert not any("ghp_abcdefghij" in t for t in texts)
    assert not any("system-reminder" in t for t in texts)
    by = store.stats()["by_author"]
    assert by["self"] >= 8 and by.get("assistant", 0) >= 2 and by.get("other", 0) == 1


def test_structure_finds_decisions_rules_and_tools(built):
    _, graph, _, out = built
    c = graph.counts()["by_type"]
    assert out["extractor"] == "patterns"
    assert c.get("Decision", 0) >= 3 and c.get("Principle", 0) >= 1 and c.get("Preference", 0) >= 2 and c.get("Goal", 0) >= 1
    tools = {n["name"] for n in graph.nodes("Tool")}
    assert {"PostgreSQL", "Rust", "React"} <= tools
    for e in graph.edges():
        assert e["modality"] in ("stated", "observed", "planned") and e["evidence"]


def test_retrieval_modes(built):
    store, graph, _, _ = built
    from doppel import retrieve
    for mode in ("lexical", "graph", "hybrid"):
        items = retrieve.retrieve(store, graph, "Why PostgreSQL and not MongoDB?", mode)
        assert items and any("PostgreSQL" in it["text"] for it in items), mode
    assert retrieve.retrieve(store, graph, "zzzz qqqq", "hybrid") == []


def test_clone_without_model_returns_records(built):
    store, graph, _, _ = built
    from doppel import clone
    out = clone.run("decide", "Should we ship the firmware update on Friday?", store, graph)
    assert "Friday" in out["answer"] and out["records"]


def test_gaps_ask_about_what_is_missing(built):
    store, graph, _, _ = built
    from doppel import gaps
    g = gaps.find(graph, store)
    kinds = gaps.summary(g)
    assert kinds.get("empty area", 0) >= 3            # no people, organizations, stories on record
    assert any("Why?" in x["question"] for x in g)    # decisions without a recorded reason
    before = len(g)
    gap = next(x for x in g if x.get("slot") == "rationale")
    gaps.record_answer(store, graph, gap, "Because the farms have no cell coverage.")
    assert graph.get(gap["target"])["rationale"].startswith("Because")
    assert len(gaps.find(graph, store)) < before


def test_eval_runs_without_model(built):
    store, graph, _, _ = built
    from doppel import evals
    r = evals.run(store, graph, n=16, judge=False)
    assert r["table"]["hybrid"]["recall"]["hit"] is not None
    assert r["table"]["none"]["recall"]["hit"] == 0.0


def test_ontology_keeps_the_core_closed():
    from doppel import ontology
    assert ontology.normalize_type("hackathon") == ("Event", "hackathon")
    assert ontology.normalize_type("whatever_thing") == ("Topic", "whatever_thing")
    assert ontology.normalize_relationship("works on")[0] == "RELATES_TO"
    assert ontology.normalize_relationship("worked on") == ("WORKED_ON", None)


def test_cli_smoke(built, capsys):
    from doppel import cli
    cli.main(["status"]); cli.main(["gaps", "--limit", "5"]); cli.main(["context", "PostgreSQL"])
    out = capsys.readouterr().out
    assert "Persona card" in out and "Questions that would complete" in out


def test_mcp_server_answers_from_the_records(built):
    import io, json
    from doppel import mcp
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "doppel_context", "arguments": {"query": "Postgres"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "doppel_gaps", "arguments": {"limit": 3}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}]
    out = io.StringIO()
    mcp.serve(io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out)
    r = {x["id"]: x for x in map(json.loads, out.getvalue().splitlines())}
    assert len(r) == 5                                   # the notification gets no reply
    assert r[1]["result"]["serverInfo"]["name"] == "doppel"
    assert {t["name"] for t in r[2]["result"]["tools"]} >= {"doppel_context", "doppel_gaps", "doppel_answer"}
    text = r[3]["result"]["content"][0]["text"]
    assert "Persona card: Mina Park" in text and "## Records\n[1]" in text
    assert not r[4]["result"]["isError"] and "?" in r[4]["result"]["content"][0]["text"]
    assert r[5]["error"]["code"] == -32602
