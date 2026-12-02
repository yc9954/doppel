# Privacy

doppel builds a detailed model of one person. It is designed so that the model stays with that person.

## What stays local

Everything doppel stores is under `~/.doppel/` (or `DOPPEL_HOME`), created with owner-only permissions: the manifest of scanned
files, the text units, the graph, the persona card, evaluation reports. There is no telemetry and no account.

## What leaves the machine

Only prompts to the language model you configured: batches of your text during `doppel structure`, and the persona card plus
retrieved records during `ask`, `decide`, `draft`, `critique` and `eval`. With `DOPPEL_LLM=none` nothing leaves at all.

## What is never read

Files that look like credentials (`.env`, key files, keychains, `credentials*`, `secrets*`, `id_rsa` and similar), anything under
`Library`, caches, dependency folders and version-control internals.

## What is removed before storing

Text is passed through a redactor on the way in. Private keys, API keys and tokens (Anthropic, OpenAI, GitHub, Hugging Face, Slack,
AWS, Google), JWTs, bearer tokens, credentials inside URLs, `password = ...` style assignments, card numbers and national ID
numbers are replaced with `[redacted:<kind>]`. The count is reported by `doppel collect`. Redaction is pattern-based and can miss
unusual formats; look at `doppel scan` before collecting and use `exclude` in `config.json` for folders that should not be read.

## Other people

Messages from other people in chat exports are stored as context and marked `other`. They are not used as evidence about you, and
the clone is not built to imitate them. Think before pointing doppel at conversations other people expected to stay private.

## Deleting

`doppel forget` removes the graph and every file doppel created.

## This repository

Contains code, documentation, aggregate research numbers and a fictional test persona. No real person's data. Local research
folders, stores and `.rl`/`.sqlite`/`.jsonl` files are git-ignored.
