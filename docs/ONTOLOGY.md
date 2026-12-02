# Ontology

The whole vocabulary. Kept small on purpose: a clone reasons with types it can count on.

## Node types

| Type | What it is | Properties | A complete node also has |
|---|---|---|---|
| `Person` | The owner (id person:self) or someone in their life. | name, description | ← KNOWS Person |
| `Organization` | A company, school, team, club or community. | name, description | ← HAS_ROLE Person |
| `Project` | Something built or worked on over time. | name, description, period | → AIMS_FOR Goal; → FACES Problem; → USES Tool; ← WORKED_ON Person; → RESULTED_IN Claim |
| `Event` | A dated occurrence: competition, program, talk, trip, milestone. | name, date | ← PARTICIPATED_IN Person |
| `Artifact` | A concrete output: document, repository, product, paper, video. | name, description | – |
| `Tool` | A tool, language, framework, method or skill. | name | – |
| `Topic` | A subject or concept. Also the home for types outside the core. | name | – |
| `Goal` | Something the person wants, short or long term. | name, status | → MOTIVATED_BY Principle |
| `Problem` | A difficulty, obstacle or open question. | name, status | – |
| `Decision` | One concrete choice: the situation, what was chosen, what was rejected, and why. | situation, choice, rationale, date | → ABOUT |
| `Principle` | A standing rule of judgement, with the condition under which it applies. | statement, condition | ← APPLIED Decision |
| `Preference` | A taste or habit: how the person likes to work, write, talk, eat, spend time. | statement, domain | – |
| `Claim` | A result or fact about the person that someone could dispute: award, score, title. | statement, verification | – |
| `Episode` | A short story with a beginning, a turn and an outcome. | name, summary, period | – |
| `StyleSample` | A verbatim passage written by the person, kept as a voice exemplar. | text, register | – |

The last column drives `doppel gaps`: a node missing one of these produces a question.

## Relationships

| Relationship | Between |
|---|---|
| `KNOWS` | Person - Person |
| `HAS_ROLE` | Person - Organization (props: title, from, to) |
| `MEMBER_OF` | Person - Organization |
| `WORKED_ON` | Person - Project (props: role) |
| `PARTICIPATED_IN` | Person - Event |
| `CREATED` | Person - Artifact |
| `USES` | Person or Project - Tool |
| `PART_OF` | anything - its container |
| `AIMS_FOR` | Person or Project - Goal |
| `FACES` | Person or Project - Problem |
| `RESULTED_IN` | Project or Event - Claim or Artifact |
| `DECIDED` | Person - Decision |
| `ABOUT` | Decision, Episode, Preference or Principle - what it concerns |
| `APPLIED` | Decision - Principle |
| `HOLDS` | Person - Principle |
| `PREFERS` | Person - Preference |
| `MOTIVATED_BY` | Goal or Decision - Principle |
| `EXPERIENCED` | Person - Episode |
| `WROTE` | Person - StyleSample |
| `LEARNED` | Person - Tool or Topic |
| `INTERESTED_IN` | Person - Topic |
| `PRECEDES` | earlier - later |
| `CONTRADICTS` | a fact - a fact it conflicts with |
| `SUPERSEDES` | newer fact - older fact |
| `RELATES_TO` | fallback when nothing above fits (props: label) |

Anything else becomes `RELATES_TO` with the proposed name kept in `label`.

## How we know (modality)

Every relationship carries one. Listed from strongest to weakest.

| Modality | Meaning | Weight in ranking |
|---|---|---|
| `verified` | Checked against an independent source. | 1.0 |
| `stated` | The person said it directly, in their own words. | 0.95 |
| `observed` | Seen in an artifact (file, commit, record), not said. | 0.85 |
| `requested` | The person asked for it. Not evidence that it was done. | 0.6 |
| `planned` | An intention or plan. Not evidence that it happened. | 0.5 |
| `hypothesized` | The person floated it as a guess or idea. | 0.4 |
| `reported` | Someone else said it about the person. | 0.5 |
| `inferred` | Derived by the extractor from context. | 0.35 |

When the same relationship is seen again with stronger support, the stronger modality and its quote replace the weaker; evidence accumulates.

## Life domains

Coverage is also checked against a fixed list of areas, so that what never appears in files still gets asked about.

| Area | Counted by | First question when empty |
|---|---|---|
| identity | Person | In two or three sentences, how would you introduce yourself to a stranger? |
| people | Person | Who are the five people whose opinion changes what you do? What is each one to you? |
| education and work history | Organization | List the schools and workplaces you have belonged to, with rough dates and your role in each. |
| projects | Project | Which three projects best show what you can do, and what was your own part in each? |
| skills and tools | Tool | What can you do without looking anything up, and what did you learn most recently? |
| goals | Goal | What do you want to be true a year from now? Five years from now? |
| values and principles | Principle | What would you refuse to do even if it paid well or saved time? |
| decisions | Decision | Describe a recent decision you are proud of and one you would redo. What did you weigh? |
| preferences and taste | Preference | How do you like to receive feedback, and how do you give it? |
| stories | Episode | What is a story you find yourself retelling? What does it say about you? |
| voice | StyleSample | Paste three things you wrote yourself, without help, for different readers (a friend, a boss, the public). |
| problems and worries | Problem | What is unresolved for you right now? |

## In the database

```cypher
(:Doppel:<Type> {id, type, name, description, subtype?, ...})
(:Doppel)-[:<RELATIONSHIP> {id, modality, evidence: [unit ids], quote, ts, ...}]->(:Doppel)
(:Doppel)-[:EVIDENCED_BY]->(:DoppelUnit {id, kind, author, ts, locator, text})
(:DoppelSource {id, path, kind})-[:CONTAINS]->(:DoppelUnit)
```

The owner is the node `person:self`.
