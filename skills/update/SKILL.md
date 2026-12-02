---
name: update
description: Bring the user's clone up to date with new or changed files, or add a specific folder or file. Use for "update my clone", "add this folder", "re-read my notes".
argument-hint: [folder to add]
allowed-tools: Bash(doppel scan *) Bash(doppel collect) Bash(doppel structure *) Bash(doppel status) Bash(doppel units *) Bash(doppel apply) Bash(doppel schema)
---

# Update

1. `doppel scan` (or `doppel scan --root "$ARGUMENTS"` for one folder). Report what is new.
2. `doppel collect`. Unchanged files are skipped; report new units and redactions.
3. `doppel structure`. If `doppel status` shows `model access: none`, structure the pending units yourself the way the
   `archivist` agent does.
4. `doppel status`, then say in two lines what was added to the graph.
