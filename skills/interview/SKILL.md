---
name: interview
description: Find what is missing from the user's graph and ask them about it, then record the answers as evidence. Use when the user wants to complete or improve their clone, after a build, or when the clone keeps answering "no record".
argument-hint: [number of questions, default 10]
allowed-tools: Bash(doppel gaps *) Bash(doppel answer *) Bash(doppel persona)
---

# Interview

1. Run `doppel gaps --json --limit ${ARGUMENTS:-10}`. Each item has `question`, `kind`, `why`, `target` and sometimes `slot`.
2. Ask one question at a time, in the user's language. Translate the question naturally; keep names as they are.
   Say briefly why you are asking when it helps ("three projects have no recorded outcome").
3. Take the answer as given. Do not polish, summarise or extend it: the user's own wording is the evidence.
   If the answer is vague, ask one follow-up for the concrete case, date or person. If they skip, move on.
4. Record each answer:
   `doppel answer --question "<the question>" --answer "<their words>" --target "<target>" --slot "<slot>"`
   (omit `--target`/`--slot` when the item has none).
5. After the last one, run `doppel gaps --limit 5` and tell the user how many gaps remain and which areas are still empty.

Questions about other people, health, money or relationships are the user's to decline. Never press.
