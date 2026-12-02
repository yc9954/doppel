# Research notes: how to define a person, and how to act like them

What was tried while building doppel, what the measurements said, and what the product does as a result. The subject was one real
person's data, studied locally with their consent: about 30,000 messages they wrote to AI assistants over a year, already organised
into a knowledge graph. Only aggregate numbers appear here. The scripts in `scripts/` rerun every experiment on any doppel home.

Short version:

1. An open vocabulary does not hold a person. A closed core of 15 node types does.
2. For a personal clone, graph retrieval beats chunk retrieval by a wide margin, both for finding one record and for gathering
   connected facts. This is why doppel stores a graph and does not ship an AutoRAG-style chunk pipeline as its main path.
3. Three details did most of the work in graph retrieval: character n-gram BM25, neighbour names in each node's search text, and
   pulling in shared hubs. A common default (rank fusion of graph and text results) made things worse.
4. Records make the clone *certain* more than they make it *right* on easy questions. Our decision test was too easy to
   separate structures on accuracy (a clone that knows nothing scored about 80%); what it did show is that with a graph the clone answers real questions about the person 92% of the time
   against 42% with chunk search, and none of the structures invented answers to made-up ones.
5. Asked for free-text predictions instead of multiple choice, the structures do separate: the clone names the same choice 13%
   of the time with no records or with chunk search, 20% with the graph, 28% with graph and text.
6. Voice comes from samples. Without them 3% of drafts passed for the owner's writing; with ten samples and an instruction not
   to tidy up, 43% did (50% would be indistinguishable).
7. Extraction is now the weakest link, not retrieval. doppel's own single-pass extraction found a decision in 5 of 60 messages
   known to hold one; treating corrections as decisions raised that to 25, and showing the model the preceding turn to 39.
8. What files contain is narrow. Completing a person needs questions, and the questions need to be planned, not just ranked.

## 1. The shape of the ontology

**Observation.** The starting graph had been built with a free vocabulary: 22,287 entities in 449 types and 32,301 relationships
under 2,819 names. Two thirds of the entities were bookkeeping (conversations, source spans). Among the rest, most relationship
names occurred a handful of times. There was one `person` node (the owner), nine organizations, and no relationship linking any
project to another person. Nothing could be asked of this graph in general ("which projects lack an outcome?") because no two
projects were described the same way.

**What we did.** Defined a closed core ([docs/ONTOLOGY.md](../docs/ONTOLOGY.md)): 15 node types, 25 relationships, 8 modalities.
Unknown types fold into `Topic` with the original label kept as `subtype`; unknown relationships into `RELATES_TO` with a `label`.
Mapping the real graph into it kept 2,988 nodes (the person-relevant ones) and 3,482 relationships, of which 63% landed on a core
relationship and 37% on `RELATES_TO`.

**Why these types.** They are what the clone's four jobs need. Answering needs `Project`, `Organization`, `Event`, `Claim`.
Deciding needs `Decision` (situation, choice, alternatives, rationale), `Principle` (with the condition under which it applies)
and `Preference`. Writing needs `StyleSample`. Staying honest needs modality on every relationship: in the source graph the most
common way a fact was known was "the person asked for this", which is not evidence that it happened.

**Each type declares what a complete node looks like** (`expects` and `slots` in `ontology.py`). That is what makes gaps
computable.

## 2. Chunk retrieval or graph retrieval

The question behind "AutoRAG, or search over the graph database?". AutoRAG and similar tools tune a chunk pipeline (chunking,
sparse and dense retrievers, rerankers) against a question set. That optimises within one family. We compared the families.

**Setup.** 60 past decisions were sampled. For each, a separate model wrote a natural question whose answer is that decision,
paraphrased so that it does not reuse the record's wording (experiment A). For experiment B, each project with at least four
recorded tools, problems and goals (17 projects) was asked about all of them at once. Chunk retrieval ran over the 29,786 raw
messages; graph retrieval over the 2,988-node graph built from the same messages.

**A. Finding one record** (hit = the decision node, or a message that supports it, is in the top k)

| Method | hit@5 | hit@10 | MRR |
|---|---|---|---|
| Chunks, keyword full-text (SQLite FTS5, trigram) | 0.05 | 0.08 | 0.03 |
| Chunks, TF-IDF over character 2–3-grams | 0.05 | 0.05 | 0.01 |
| **Graph** | **0.70** | **0.87** | **0.43** |
| Hybrid, graph first then text (shipped) | 0.70 | 0.80 | 0.44 |
| Hybrid, rank fusion of graph and TF-IDF | 0.55 | 0.70 | 0.34 |

**B. Gathering connected facts** (share of a project's recorded tools, problems and goals named in the retrieved context)

| Method | Neighbours named | Context size | Named per 1,000 characters |
|---|---|---|---|
| Chunks, keyword | 0.005 | 10,260 | 0.000 |
| Chunks, TF-IDF | 0.000 | 4,769 | 0.000 |
| **Graph** | **0.66** | 5,540 | **0.119** |
| Hybrid (shipped) | 0.43 | 9,464 | 0.045 |

**Reading.** A person's raw text is a poor retrieval target. Messages are long, full of pasted material, and the sentence that
carries a decision (typically a short correction in the middle of a long exchange) shares almost no words with a later question about it. Structuring the text
once, into short nodes that state the decision in plain terms, is what makes it findable. And facts about one project are spread
over months of messages; only the graph has them one hop apart.

**Decision.** Graph retrieval is the main path. Raw text is kept, loaded next to the graph and linked from every fact
(`EVIDENCED_BY`), for two reasons: to show the source of any claim, and to fill context with the owner's own words when the graph
is thin. A chunk-only pipeline, however well tuned, starts from the wrong unit.

**Limits of this comparison.** Neural embedding retrievers and rerankers were not tested (nothing was sent to an embedding
service, and no local model was installed); they would raise the chunk numbers, probably a lot for experiment A and little for B.
One person, one language mix (mostly Korean), questions about decisions only. The graph was built by a careful model-assisted
process; a graph built by doppel's pattern fallback would do worse.

### What made graph retrieval work

Measured on experiment A (hit@10) and B (neighbours named), in the order tried:

| Step | A | B | Note |
|---|---|---|---|
| Full-text index on node name and description, trigram | 0.42 | 0.52 | the obvious first version |
| BM25 over character 2–3-grams of node text | 0.75 | – | no tokenizer needed; handles Korean particles and mixed scripts |
| + names of each node's neighbours in its search text | 0.90 | 0.10 | a decision becomes findable by the project it is about. B collapsed: decisions now outrank the project itself |
| + boost when the node's name is in the query, + hubs (a node several matches point to joins the seeds) | 0.80 | 0.66 | B recovered, but hubs took top ranks from direct matches |
| + hubs ranked just below direct matches (shipped) | 0.87 | 0.66 | |

Also tried and dropped: adding the verbatim quote to the node's search text (0.90 → 0.85 on A; quotes add noise), and reciprocal
rank fusion as the hybrid rule (weak text matches displace good facts).

## 3. Which clone structure predicts decisions

**Setup.** 40 real past decisions were turned into three-way choices by a separate model: a neutral description of the situation,
the option actually chosen, and two plausible alternatives. Each decision and the messages behind it were hidden from the clone,
which then chose under five structures. Chance is 0.33. The same run mixed 12 real questions about the person with 10 questions
about things that never happened.

| Structure | Decision accuracy | Confident predictions (all correct) | Answers a real question | Invents an answer to a made-up one |
|---|---|---|---|---|
| none (no knowledge of the person) | 0.78 | 0 of 40 | 0.00 | 0.00 |
| persona card | 0.88 | 2 | 0.00 | 0.00 |
| card + chunk search | 0.85 | 8 | 0.42 | 0.00 |
| card + graph | 0.85 | 15 | 0.92 | 0.00 |
| card + graph + text (shipped) | 0.88 | 15 | 0.92 | 0.00 |

**Reading, honestly.**

- The decision test did not separate the structures. A model that knows nothing about the person gets 78%, so most items could be
  answered by good sense; with 40 items the differences between 0.85 and 0.88 are noise. The gain from knowing the person at all
  (0.78 → 0.85–0.88) is suggestive, not established.
- What the records changed was certainty. With the graph the clone marked 15 predictions as high confidence and all 15 were right;
  with chunk search 8; with the card alone 2. A clone that knows when it has a precedent is more useful than its raw accuracy says.
- On plain questions about the person the structures differ sharply: the graph answers 92%, chunk search 42%, the card alone 0%.
- No structure invented an answer to any of the 10 made-up questions. The instruction to say "no record" held in this test.

**Second run, all 54 usable items, with per-item outcomes.**

| Structure | Decision accuracy | Confident predictions (all correct) | Accuracy on the 10 items a stranger got wrong |
|---|---|---|---|
| none | 0.81 | 0 of 54 | 0 of 10 (by construction) |
| persona card | 0.87 | 1 | 4 |
| card + chunk search | 0.81 | 12 | 4 |
| card + graph | 0.85 | 20 | 6 |
| card + graph + text (shipped) | 0.87 | 21 | 7 |

Overall accuracy again does not separate the structures. The two columns on the right repeat the first run's pattern: more
confident predictions with the graph, every one of them correct in both runs (15 and 21), and on the items where good sense picks
wrong, the order is hybrid 7, graph 6, chunks 4, card 4. Ten items chosen by one condition's failures is a small and biased
sample (any other condition looks better on them by regression alone), so read the order, not the sizes.

### A harder test: free-text prediction

Same 54 items, no options shown. The clone states what the person decided; a judge that sees only the situation, the real
choice and the prediction grades it 2 (same choice), 1 (partly) or 0 (different or too vague).

| Structure | Mean score (0–1) | Same choice | Different choice |
|---|---|---|---|
| none | 0.39 | 13% | 35% |
| persona card | 0.44 | 13% | 26% |
| card + chunk search | 0.45 | 13% | 22% |
| card + graph | 0.51 | 20% | 19% |
| card + graph + text (shipped) | **0.52** | **28%** | 24% |

Here the order is clean. The card and chunk search make predictions less wrong but do not make them right more often; exact
hits come only with the graph, and most with graph plus text. 54 items is still a small sample (a difference of 13% and 28% is
about 7 and 15 items), and one judge model graded everything. Stated confidence was not reliable in this format (with the shipped
structure, 5 of 8 "high" predictions were exact), unlike in multiple choice.

**What this means for the design.** The persona card carries the stable part (rules, preferences, voice) and is always in
context; the graph supplies precedents per question; the prompt tells the clone to report confidence by whether a close precedent
exists. That is the structure `doppel decide` uses.

**On testing.** Multiple choice with model-written distractors is too easy to rule out; free text graded by a judge is harder and
separates structures, at the price of trusting the judge. `doppel eval` uses the free-text form. A stronger benchmark would use
only choices that differ from the sensible default.

## 4. Voice

**Setup.** 30 short messages the person really wrote were held out and each reduced by a model to a neutral statement of intent.
The clone rewrote each intent under three structures. A judge saw eight other real messages as reference and two candidates, the
real message and the draft, in random order, and picked the real one. `fooled` is how often it picked the draft.

| Structure | Fooled the judge | Draft length / real length (median) |
|---|---|---|
| no samples | 3% | 3.2× |
| ten real samples in the prompt | 37% | 1.2× |
| ten samples + "work out their habits first; do not make it more polite, complete or organised" (shipped) | 43% | 1.2× |

**Reading.** Without samples the draft is recognisable almost every time, and length alone gives it away: a model writes three
times as much as this person does. Verbatim samples do nearly all the work; telling the model not to tidy up adds a little
(2 of 30 items, within noise). 43% is close to, not at, the 50% of an indistinguishable writer.

**In the product.** `StyleSample` nodes are kept verbatim, four go into the persona card, and `doppel draft` adds up to ten more
with the instruction above. **Caveat:** the person's only recorded writing was messages to AI assistants, so this measures that
register. Nothing here says whether the clone can write their e-mail or public posts; `doppel gaps` asks for samples in other
registers for that reason.

## 5. Extraction: the product's own path on real text

Everything above used a graph built earlier by a slow, multi-pass, model-assisted review. The product has to build its graph in
one pass. We ran `doppel structure` (model extraction) on 210 real messages: 60 known to carry one of the test decisions, 150 at
random.

| | First prompt | Revised prompt | Revised prompt + preceding turn (shipped) |
|---|---|---|---|
| Nodes / relationships | 132 / 146 | 143 / 181 | 255 / 323 |
| Relationships with a quote found verbatim in the cited message | 143 of 146 | 174 of 181 | 311 of 323 |
| Share that fell outside the core relationships (`RELATES_TO`) | 5.5% | 0.6% | 3.1% |
| Decision nodes | 5 | 46 | 72 |
| … with a reason recorded | 2 | 8 | 21 |
| … linked to what they concern | 4 | 31 | 50 |
| Of 60 messages known to carry a decision: a Decision extracted | 5 | 25 | 39 |
| … any fact extracted | 32 | 38 | 51 |
| Paraphrased question finds the record of that message (hit@10) | 0.20 | 0.20 | 0.40 |

All three columns were scored by one script on the same 210 messages. In the third, the assistant turn immediately before a
message was attached as context where one existed (76 of the 210); it is shown to the model as context and never cited.

**Reading.** Precision was good from the start: quotes are real, the closed vocabulary holds. Recall of decisions was terrible.
The first prompt told the model to skip "one-off instructions", and in conversations with an assistant a person's decisions *are*
instructions and corrections ("no, do it the other way"). Saying so in the prompt took decisions from 5 to 46.

The second gain came from context. "No, the other one" means nothing alone; with the assistant's previous turn the model can say
what was rejected and why. Decisions went from 46 to 72, those with a reason from 8 to 21, and retrieval on the extracted graph
doubled. One bug surfaced here: the context lookup took the nearest earlier turn rather than the one immediately before, which
would have attached the wrong context; it now takes only the immediately preceding turn.

It is still short of the reviewed graph: a decision is found in 39 of 60 messages, and retrieval reaches 0.40 where the reviewed
graph reaches 0.87 (that figure counts any cited message of the decision, a slightly easier target). So extraction remains the
first thing to improve. Still open: messages are cut at 3,000 characters; only the one preceding turn is used, not the thread;
a third of decisions have no link to a project; 51 of 72 have no reason. One run per column, so small differences are noise.

## 6. Completing the person: questions

Run on the mapped graph, the gap finder reported 1,653 gaps: 7 empty areas (identity, people, taste, voice), 815 missing links,
829 missing details. Three things were learned by reading its output.

- **Ranking alone is useless.** The top 45 gaps were the same two questions ("who else worked on it?", "how did it turn out?")
  asked of 23 projects in a row. `gaps.plan` now bundles questions about one thing and discounts a kind of question each time it
  is picked, so one sitting covers areas, projects, claims, decisions, rules and goals.
- **Modality can mislead the gap finder.** 780 gaps said "you asked for this, did it happen?" about decisions. A choice does not
  have an outcome in that sense. Outcome questions are now limited to relationships that describe doing something.
- **The largest holes are not in the files at all.** No other people, no values stated as such, no writing in the person's own
  unassisted voice, almost nothing before the most recent year. A fixed list of life areas (`LIFE_DOMAINS`) is checked regardless
  of what the files contained, and empty areas are asked first.

The questions that pay most for a clone are the ones whose answer carries a reason or a condition: 163 of 800 decisions had a
choice but no reason, and all 138 rules of judgement lacked the condition under which they apply.

## 7. What we would do next

- A decision benchmark of counter-intuitive choices, written from the person's corrections ("no, not that, because…").
- Embedding retrieval over nodes, compared against the n-gram ranker, with a local model.
- Extraction recall: give the model more of the thread than one preceding turn, add a second pass over messages that yielded
  nothing, link every decision to its project, and measure against the reviewed graph again.
- Voice in registers other than chat, once the person supplies samples.

## Reproducing

```bash
export DOPPEL_HOME=~/.doppel
python research/scripts/retrieval_experiment.py test-items.json     # A needs test items; B runs without
python research/scripts/decision_experiment.py test-items.json --fake made-up-questions.json
python research/scripts/decision_experiment.py test-items.json --free     # free text, blind judge
python research/scripts/voice_experiment.py
```

`test-items.json` is a list of `{id, recall_question, situation, options[3], answer_index, usable}` where `id` is a Decision node
id. Ours was written by a model from 60 sampled decisions with instructions to paraphrase, to describe the situation without
hinting at the choice, and to make the three options equally plausible. The file is personal and is not in this repository.
