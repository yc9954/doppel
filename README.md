# doppel

Build a clone of yourself from the files on your own computer.

`doppel` reads what you have written (notes, AI chat logs, messenger exports, commit history), turns it into a small typed graph
of who you are (projects, decisions, rules of judgement, preferences, goals, voice), stores that graph in
[RelateDB](https://relatedb.ai), and answers, decides, drafts and reviews as you, citing the records it used. Where the picture
is thin it asks you questions and files your answers as evidence.

Everything stays on your machine. The only thing that leaves is the prompt sent to the language model you choose, and you can run
without one.

## Install

```bash
uv tool install git+https://github.com/yc9954/doppel      # or: pipx install git+https://github.com/yc9954/doppel
```

or from a checkout: `./install.sh`. Python 3.10+. The graph database is embedded (a single file), so there is no server to set up.

## Build your clone

```bash
doppel init        # your name, the names that mean "me", the folders to read
doppel scan        # lists what it would read, by kind. Nothing is read yet.
doppel collect     # reads the files into local text units; secrets are stripped on the way in
doppel structure   # turns text into the graph, loads text + graph into RelateDB, writes the persona card
```

`doppel build` runs the last three in one go. Then:

```bash
doppel ask "what are you working on, and why?"
doppel decide "ship the update on Friday or wait until Monday?"
doppel draft "a short note telling the team I will be a day late"
doppel critique < proposal.md
doppel gaps        # what is missing, as questions for you
doppel interview   # answer them; answers go back in as evidence
doppel eval        # measure how well the clone matches you
```

## What it reads

| Source | Where | Whose words |
|---|---|---|
| Notes and documents | `.md .txt .org .rst .tex` under your folders (`.pdf .docx` with `doppel[docs]`) | yours |
| Claude Code and Codex sessions | `~/.claude/projects`, `~/.codex/sessions` | your messages are evidence; the assistant's are context only |
| ChatGPT export | `conversations.json` | same |
| Messenger export | `KakaoTalk*.csv` (date, sender, message) | rows sent under your name |
| Git history | repositories under your folders | commits authored by you |

Only text you wrote is used to learn how you think. Harness wrappers, tool output and other people's messages are kept apart.

## How it works

```
files ──scan──▶ manifest ──collect──▶ units (text, author, date; secrets removed)
                                        │
                                   structure (model, or patterns without one)
                                        ▼
        RelateDB:  (:Doppel:Decision|Project|Principle|…) ─[how we know, quote]─▶ …
                   (:Doppel)─[:EVIDENCED_BY]─▶(:DoppelUnit)◀─[:CONTAINS]─(:DoppelSource)
                                        │
   persona card (always in context)  +  graph retrieval (per question)  ──▶  clone
                                        │
                              gaps ──▶ questions ──▶ your answers ──▶ back into the graph
```

**A small closed ontology.** Fifteen node types and twenty-five relationships ([docs/ONTOLOGY.md](docs/ONTOLOGY.md)). Anything
else an extractor proposes becomes a `Topic` with its original label kept as a subtype. An open vocabulary sprawls: the graph this
project was first studied on had 449 entity types and 2,819 relationship names, most used once, and nothing could be asked of it
systematically.

**Every relationship says how it is known.** `stated`, `observed`, `verified`, `requested`, `planned`, `hypothesized`, `reported`,
`inferred`. Asking for something is not doing it, and a plan is not a result. The clone is told to respect the difference.

**Retrieval goes through the graph.** Nodes are ranked by BM25 over character n-grams of their own text plus their neighbours'
names, then expanded along relationships, pulling in hubs that several matches share. Raw text fills the remaining room. This
beat chunk search by a wide margin in testing; the numbers and the dead ends are in [research/](research/README.md).

**The clone says "no record".** Answers come from the persona card and retrieved records only, with record numbers cited.

## Where things are stored

`~/.doppel/` (mode 0700): `graph.rl` (the RelateDB store), `evidence.sqlite` (text units and their full-text index),
`persona.md`, `config.json`. `doppel forget` deletes all of it.

Other homes for the graph: `doppel init --backend neo4j` (a Neo4j server you already run; `doppel neo4j --docker` starts one) or
`--backend sqlite`. **For agents.** `doppel mcp` is an MCP server over stdio with no extra install: `doppel_context` (persona card and cited
records for a question), `doppel_persona`, `doppel_gaps`, `doppel_answer`, `doppel_status`. It never calls a model; the agent
does the talking from the records. The Claude Code plugin registers it automatically. Elsewhere:

```json
{"mcpServers": {"doppel": {"command": "doppel", "args": ["mcp"]}}}
```

For raw Cypher instead, install the `relate` CLI and run `doppel serve`: the graph over MCP, Bolt and HTTP for graph browsers
and drivers. It listens on localhost only and asks for the credential it writes to `~/.doppel/graph.rl.auth-token` (`user:token`);
`--read-only` refuses writes.

## Language model

`doppel status` shows which one is in use. In order of preference: the Anthropic API (`ANTHROPIC_API_KEY` and `doppel[anthropic]`),
the `claude` command if you have Claude Code, or none. Without a model, extraction uses sentence patterns (coarser) and the clone
returns the records it found instead of prose. Set `DOPPEL_LLM=none|claude-cli|anthropic` to force one.

## Agents and skills (Claude Code plugin)

```
/plugin install doppel --marketplace yc9954/doppel
```

(On older Claude Code: `/plugin marketplace add yc9954/doppel`, then `/plugin install doppel@doppel`.)

| Skill | Does |
|---|---|
| `/doppel:setup` | install, scan, collect, structure, with a pause to show what will be read |
| `/doppel:ask` | answer a question as you |
| `/doppel:decide` | predict your choice, with the precedent it follows and a confidence |
| `/doppel:draft` | write in your voice; unverified facts marked `[check]` |
| `/doppel:review-as-me` | review a document or code by your recorded rules |
| `/doppel:interview` | ask you the questions that would complete the graph |
| `/doppel:update` | pick up new and changed files |
| `/doppel:fidelity-check` | run the evaluation and read it honestly |

| Agent | Role |
|---|---|
| `clone` | speaks and judges as you while you are away; never commits you to anything |
| `proxy` | does preparatory work your way, consulting the graph at each judgement call, stopping before irreversible steps |
| `interviewer` | fills gaps one question at a time |
| `archivist` | structures text into the graph when no model API is configured |
| `fidelity-critic` | audits clone-written text for unsupported or overstated claims |

## Privacy

See [docs/PRIVACY.md](docs/PRIVACY.md). In short: local files only; secret-looking strings (keys, tokens, passwords, card and ID
numbers) are replaced before text is stored; credential files are never read; nothing is uploaded except model prompts; this
repository contains no personal data, and its tests run on a fictional person.

## Limits

- The clone is as good as what you wrote down. Areas you never write about are empty until you answer `doppel interview`.
- Extraction is the weakest part. With a model, one pass found about two thirds of the decisions a careful review found in the same
  text ([research](research/README.md), section 5). Without a model it is pattern-based and coarser still.
- Drafts fooled a judge 43% of the time against real messages (50% would be indistinguishable), measured on chat messages only.
- Retrieval was tuned on one person's graph (mostly Korean, mostly work decisions). Neural embeddings were not tested.
- A prediction of what you would choose is advice to you, not a decision. The bundled agents stop before anything irreversible.

## Development

```bash
uv venv && uv pip install -e ".[dev]" && pytest
```

MIT licence.
