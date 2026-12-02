"""A small MCP server over stdio, so any agent can consult the clone's records without the relate CLI.

It does not call a model. It hands the agent the persona card and the cited records and lets the agent do the talking;
writes are limited to recording an answer the owner gave.
"""
from __future__ import annotations

import json
import sys

TOOLS = [
    {"name": "doppel_context", "description": "Persona card and the cited records relevant to a question or situation. "
     "Answer as the owner only from these; say so when the records are silent.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"}, "decision": {"type": "boolean", "description": "also fetch past decisions as precedents"},
         "k": {"type": "integer", "default": 12}}, "required": ["query"]}},
    {"name": "doppel_persona", "description": "The owner's persona card: who they are, principles, preferences, voice samples.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "doppel_gaps", "description": "Questions to ask the owner, most valuable first, about what the graph is missing.",
     "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "default": 10}}}},
    {"name": "doppel_answer", "description": "Record the owner's own answer to a question, verbatim. Never record a guess.",
     "inputSchema": {"type": "object", "properties": {"question": {"type": "string"}, "answer": {"type": "string"},
                                                    "target": {"type": "string"}, "slot": {"type": "string"}},
                     "required": ["question", "answer"]}},
    {"name": "doppel_status", "description": "Counts of nodes, relationships and text units.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def _call(name: str, a: dict) -> str:
    from . import config, gaps, persona, retrieve
    from .graph import open_graph
    from .store import Store
    store, graph = Store(), open_graph(config.load())
    if name == "doppel_context":
        q, k = a["query"], int(a.get("k") or 12)
        items = retrieve.retrieve(store, graph, q, "hybrid", k)
        if a.get("decision"):
            items = retrieve.precedents(graph, q, 6) + items
        return persona.load(graph) + "\n\n## Records\n" + retrieve.render(items)
    if name == "doppel_persona":
        return persona.load(graph)
    if name == "doppel_gaps":
        return gaps.to_markdown(gaps.find(graph, store), int(a.get("limit") or 10))
    if name == "doppel_answer":
        gaps.record_answer(store, graph, {"question": a["question"], "target": a.get("target") or "", "slot": a.get("slot")}, a["answer"])
        persona.save(graph)
        return "recorded"
    if name == "doppel_status":
        return json.dumps({"graph": graph.counts(), "evidence": store.stats()}, ensure_ascii=False)
    raise KeyError(name)


def handle(msg: dict) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:                      # notification
        return None
    def ok(result): return {"jsonrpc": "2.0", "id": mid, "result": result}
    if method == "initialize":
        from . import __version__
        return ok({"protocolVersion": params.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
                   "serverInfo": {"name": "doppel", "version": __version__}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        try:
            text, err = _call(params.get("name"), params.get("arguments") or {}), False
        except KeyError as e:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool or missing argument: {e}"}}
        except Exception as e:           # a tool failure is a result the agent can read, not a protocol error
            text, err = f"{type(e).__name__}: {e}", True
        return ok({"content": [{"type": "text", "text": text}], "isError": err})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}


def serve(inp=None, out=None) -> None:
    inp, out = inp or sys.stdin, out or sys.stdout
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            reply = handle(json.loads(line))
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()
