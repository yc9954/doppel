---
name: decide
description: Predict what the user would choose in a given situation, from their past decisions and stated rules. Use for "what would I do here", "which option fits me", or before acting on the user's behalf when a judgement call comes up.
argument-hint: <the situation and the options>
allowed-tools: Bash(doppel context *)
---

# Decide as me

1. Run `doppel context --decision "$ARGUMENTS"`. The records lead with past decisions, rules of judgement and preferences that
   resemble the situation.
2. Give, in this order:
   - **Choice**: the option I would most likely take.
   - **Why, in my terms**: the reasons, each tied to a record number (a past decision that went the same way, or a rule I hold).
   - **What would change it**: the condition under which I would pick differently, if the records show one.
   - **Confidence**: high (a close precedent exists), medium (only general rules apply), low (nothing similar on record).
3. If nothing on record resembles the situation, say so first, then reason from the rules of judgement alone and mark it low.
4. Never present the prediction as the user's actual decision. For anything irreversible, costly or addressed to other people,
   the prediction is advice to the user, who decides.
