---
name: setup
description: Install doppel and build the user's clone from the files on this computer. Use when the user wants to set up doppel, build or rebuild their personal graph, or when a doppel command reports that nothing is built yet.
allowed-tools: Bash(doppel *) Bash(command -v *) Bash(uv tool install *) Bash(pipx install *) Bash(docker ps *)
---

# Set up doppel

Goal: the user ends with a working clone, `doppel status` showing a non-empty graph.

1. Check the command exists: `command -v doppel`. If not, install it from the plugin's own checkout:
   `uv tool install "${CLAUDE_PLUGIN_ROOT}"` (or `pipx install "${CLAUDE_PLUGIN_ROOT}"`).
2. Run `doppel status`. If the owner is not set, ask the user for: their name, other names/handles/e-mail addresses that mean them,
   and which folders hold their own writing. Then run
   `doppel init --yes --name "<name>" --alias "<alias>" --root "<folder>" --backend neo4j` (repeat `--alias` and `--root` as needed).
3. Graph database. `doppel neo4j` checks the connection. If Neo4j is not running, offer three choices and let the user pick:
   start one in Docker (`doppel neo4j --docker`), use their own (`doppel neo4j --password ...`, typed by the user in their terminal,
   never by you), or skip it (`doppel init --yes --backend sqlite`).
4. Show the plan before reading anything: `doppel scan` prints how many files of each kind it found. Tell the user the counts and
   wait for a yes. Scanning lists files; nothing is read until the next step.
5. `doppel collect` reads the files into local text units with secrets removed. Report the counts and the number of redactions.
6. Structure. If `doppel status` shows `model access: none`, do the structuring yourself: follow the `archivist` agent's procedure
   (`doppel schema`, `doppel units`, `doppel apply`). Otherwise run `doppel structure`.
7. Finish with `doppel status` and `doppel gaps --limit 10`, and offer the `interview` skill to fill the gaps.

Everything stays in `~/.doppel` and the local graph database. Never copy the user's units, graph or persona card into the repository
or to any outside service.
