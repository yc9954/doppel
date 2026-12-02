---
name: fidelity-check
description: Measure how well the clone matches the user: fact recall, prediction of held-out past decisions, refusing to invent, and voice. Use for "how good is my clone", "test the clone", or after a large update.
allowed-tools: Bash(doppel eval *)
---

# Fidelity check

1. Run `doppel eval -n 40`. It builds questions from the graph, hides each tested decision from the clone, and scores answers
   under five conditions (no context, persona card, card + keyword search, card + graph, card + both).
   Without model access, run `doppel eval --retrieval-only` and report only the `found` column.
2. Report the table as is. Then say plainly:
   - whether graph or hybrid retrieval beats the card alone on recall and decisions (if not, the graph is too thin);
   - the share of answers with invented facts, by condition;
   - the weakest kind of question, and what would improve it (usually: run the `interview` skill on that area).
3. Do not round numbers up or describe a weak result as good.
