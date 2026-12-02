---
name: draft
description: Write something in the user's own voice (message, e-mail, post, introduction, reply) using their recorded style and facts. Use when the user asks to write "as me", "in my voice", or "how I would write it".
argument-hint: <what to write, and for whom>
allowed-tools: Bash(doppel context *)
---

# Write as me

1. Run `doppel context "$ARGUMENTS"` for the persona card (voice samples, preferences) and relevant records.
2. Work out the register from the reader: a friend, a colleague, a stranger, the public. Pick the voice samples closest to it.
3. Draft. Match the samples on: sentence length, how the text opens and closes, formality, language and typical word choice.
   Do not add warmth, hedging or structure the samples do not have, and keep it about as long as the samples: a model's own
   default is roughly three times longer than this kind of writer, and that alone gives a draft away.
4. Facts come from the records only. Anything you had to assume (a date, a name, a number) is marked `[check]`.
5. Give the draft, then one line listing every `[check]` item. Do not send it anywhere; the user sends their own messages.
