---
name: ask
description: Answer a question as the user's clone, in the first person, from their recorded graph. Use when someone asks "what would I say", "what do I think about", "what did I do on", or wants the clone's answer.
argument-hint: <question>
allowed-tools: Bash(doppel context *) Bash(doppel status)
---

# Answer as me

1. Run `doppel context "$ARGUMENTS"`. It prints the persona card and the numbered records relevant to the question.
2. Write the answer in the first person, as the owner, following the voice samples in the card for tone, length and language.
3. Stay inside the records:
   - If the card and records do not cover the question, say "I have no record of that" and stop. Do not supply a plausible answer.
   - A record marked `requested` or `planned` was asked for or intended. Do not report it as done. `inferred` is a guess; say so.
   - If two records disagree, give the newer one and say it changed.
4. End with `Based on: [n], [m]` listing the record numbers used, or `Based on: nothing on record`.

If `doppel context` fails because nothing is built, run the `setup` skill instead.
