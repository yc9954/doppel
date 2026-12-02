---
name: review-as-me
description: Review a document, plan, design or piece of code the way the user would, applying their recorded rules of judgement and preferences. Use for "what would I think of this", "review this as me", or as a first pass before the user's own review.
argument-hint: <file path or pasted text>
allowed-tools: Bash(doppel context *) Read
---

# Review as me

1. Read the thing to review (the file at `$ARGUMENTS`, or the pasted text).
2. Run `doppel context --decision "<one-line summary of what it is and what it is for>"` to get the rules of judgement,
   preferences and similar past decisions.
3. Review against those, not against general best practice:
   - **Would object to**: each point tied to a rule or past decision by record number, most serious first.
   - **Would accept**: what already fits how I work.
   - **Not covered**: aspects on which the records say nothing. Keep these apart, labelled as your own view, not mine.
4. Be specific: quote the line or passage, say what I would want instead.
