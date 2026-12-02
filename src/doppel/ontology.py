"""The person ontology.

A small closed core plus an open tail. The core is what the clone reasons with;
anything else an extractor proposes is kept as `Topic` with its original label in
`subtype`, so the graph never sprawls into hundreds of one-off types.

Every relationship carries how we know it (`modality`), not only what it says.
A request is not a finished action and a plan is not a result; the clone must be
able to tell them apart.
"""
from __future__ import annotations

SELF_ID = "person:self"

# --- node types -------------------------------------------------------------
# slots: properties a complete node of this type should have.
# expects: (direction, relationship, other type, question to ask when missing, weight)
NODE_TYPES: dict[str, dict] = {
    "Person": {
        "about": "The owner (id person:self) or someone in their life.",
        "slots": ["name", "description"],
        "expects": [
            ("in", "KNOWS", "Person", "How do you know {name}, and what is your relationship?", 3),
        ],
    },
    "Organization": {
        "about": "A company, school, team, club or community.",
        "slots": ["name", "description"],
        "expects": [
            ("in", "HAS_ROLE", "Person", "What was your role at {name}, and from when to when?", 3),
        ],
    },
    "Project": {
        "about": "Something built or worked on over time.",
        "slots": ["name", "description", "period"],
        "expects": [
            ("out", "AIMS_FOR", "Goal", "What were you trying to achieve with {name}?", 3),
            ("out", "FACES", "Problem", "What was the hardest problem in {name}?", 2),
            ("out", "USES", "Tool", "What tools or methods did {name} rely on?", 1),
            ("in", "WORKED_ON", "Person", "Who else worked on {name}, and what did each person do?", 3),
            ("out", "RESULTED_IN", "Claim", "How did {name} turn out? What is the result, and how can it be checked?", 3),
        ],
    },
    "Event": {
        "about": "A dated occurrence: competition, program, talk, trip, milestone.",
        "slots": ["name", "date"],
        "expects": [
            ("in", "PARTICIPATED_IN", "Person", "What was your part in {name}?", 2),
        ],
    },
    "Artifact": {
        "about": "A concrete output: document, repository, product, paper, video.",
        "slots": ["name", "description"],
        "expects": [],
    },
    "Tool": {
        "about": "A tool, language, framework, method or skill.",
        "slots": ["name"],
        "expects": [],
    },
    "Topic": {
        "about": "A subject or concept. Also the home for types outside the core.",
        "slots": ["name"],
        "expects": [],
    },
    "Goal": {
        "about": "Something the person wants, short or long term.",
        "slots": ["name", "status"],
        "expects": [
            ("out", "MOTIVATED_BY", "Principle", "Why does “{name}” matter to you?", 2),
        ],
    },
    "Problem": {
        "about": "A difficulty, obstacle or open question.",
        "slots": ["name", "status"],
        "expects": [],
    },
    "Decision": {
        "about": "One concrete choice: the situation, what was chosen, what was rejected, and why.",
        "slots": ["situation", "choice", "rationale", "date"],
        "expects": [
            ("out", "ABOUT", None, "What was the decision “{name}” about?", 1),
        ],
    },
    "Principle": {
        "about": "A standing rule of judgement, with the condition under which it applies.",
        "slots": ["statement", "condition"],
        "expects": [
            ("in", "APPLIED", "Decision", "Can you give a concrete case where you applied “{name}”?", 2),
        ],
    },
    "Preference": {
        "about": "A taste or habit: how the person likes to work, write, talk, eat, spend time.",
        "slots": ["statement", "domain"],
        "expects": [],
    },
    "Claim": {
        "about": "A result or fact about the person that someone could dispute: award, score, title.",
        "slots": ["statement", "verification"],
        "expects": [],
    },
    "Episode": {
        "about": "A short story with a beginning, a turn and an outcome.",
        "slots": ["name", "summary", "period"],
        "expects": [],
    },
    "StyleSample": {
        "about": "A verbatim passage written by the person, kept as a voice exemplar.",
        "slots": ["text", "register"],
        "expects": [],
    },
}

# --- relationships ----------------------------------------------------------
RELATIONSHIPS: dict[str, str] = {
    "KNOWS": "Person - Person",
    "HAS_ROLE": "Person - Organization (props: title, from, to)",
    "MEMBER_OF": "Person - Organization",
    "WORKED_ON": "Person - Project (props: role)",
    "PARTICIPATED_IN": "Person - Event",
    "CREATED": "Person - Artifact",
    "USES": "Person or Project - Tool",
    "PART_OF": "anything - its container",
    "AIMS_FOR": "Person or Project - Goal",
    "FACES": "Person or Project - Problem",
    "RESULTED_IN": "Project or Event - Claim or Artifact",
    "DECIDED": "Person - Decision",
    "ABOUT": "Decision, Episode, Preference or Principle - what it concerns",
    "APPLIED": "Decision - Principle",
    "HOLDS": "Person - Principle",
    "PREFERS": "Person - Preference",
    "MOTIVATED_BY": "Goal or Decision - Principle",
    "EXPERIENCED": "Person - Episode",
    "WROTE": "Person - StyleSample",
    "LEARNED": "Person - Tool or Topic",
    "INTERESTED_IN": "Person - Topic",
    "PRECEDES": "earlier - later",
    "CONTRADICTS": "a fact - a fact it conflicts with",
    "SUPERSEDES": "newer fact - older fact",
    "RELATES_TO": "fallback when nothing above fits (props: label)",
}

# --- how we know ------------------------------------------------------------
# Ordered roughly from strongest to weakest support.
MODALITIES: dict[str, str] = {
    "verified": "Checked against an independent source.",
    "stated": "The person said it directly, in their own words.",
    "observed": "Seen in an artifact (file, commit, record), not said.",
    "requested": "The person asked for it. Not evidence that it was done.",
    "planned": "An intention or plan. Not evidence that it happened.",
    "hypothesized": "The person floated it as a guess or idea.",
    "reported": "Someone else said it about the person.",
    "inferred": "Derived by the extractor from context.",
}
MODALITY_WEIGHT = {"verified": 1.0, "stated": 0.95, "observed": 0.85, "requested": 0.6,
                   "planned": 0.5, "hypothesized": 0.4, "reported": 0.5, "inferred": 0.35}

# --- life domains -----------------------------------------------------------
# Coverage check that does not depend on what happened to be in the files.
# (domain, which node types count as coverage, seed questions for an empty domain)
LIFE_DOMAINS: list[tuple[str, list[str], list[str]]] = [
    ("identity", ["Person"], [
        "In two or three sentences, how would you introduce yourself to a stranger?",
        "What do people who know you well say about you that strangers would not guess?",
    ]),
    ("people", ["Person"], [
        "Who are the five people whose opinion changes what you do? What is each one to you?",
        "Who do you ask first when you are stuck, and for what kind of problem?",
    ]),
    ("education and work history", ["Organization"], [
        "List the schools and workplaces you have belonged to, with rough dates and your role in each.",
    ]),
    ("projects", ["Project"], [
        "Which three projects best show what you can do, and what was your own part in each?",
    ]),
    ("skills and tools", ["Tool"], [
        "What can you do without looking anything up, and what did you learn most recently?",
    ]),
    ("goals", ["Goal"], [
        "What do you want to be true a year from now? Five years from now?",
        "What are you deliberately not pursuing right now?",
    ]),
    ("values and principles", ["Principle"], [
        "What would you refuse to do even if it paid well or saved time?",
        "When two good things conflict (speed and depth, honesty and kindness), which usually wins for you, and when does the other one win?",
    ]),
    ("decisions", ["Decision"], [
        "Describe a recent decision you are proud of and one you would redo. What did you weigh?",
    ]),
    ("preferences and taste", ["Preference"], [
        "How do you like to receive feedback, and how do you give it?",
        "What do you find ugly or annoying in other people's work?",
    ]),
    ("stories", ["Episode"], [
        "What is a story you find yourself retelling? What does it say about you?",
        "What was the hardest stretch of the last two years, and how did you get through it?",
    ]),
    ("voice", ["StyleSample"], [
        "Paste three things you wrote yourself, without help, for different readers (a friend, a boss, the public).",
    ]),
    ("problems and worries", ["Problem"], [
        "What is unresolved for you right now?",
    ]),
]

CORE_TYPES = set(NODE_TYPES)


def normalize_type(label: str) -> tuple[str, str | None]:
    """Map any proposed type onto the core. Returns (core type, subtype or None)."""
    if not label:
        return "Topic", None
    key = "".join(ch for ch in label.title() if ch.isalnum())
    aliases = {
        "Company": "Organization", "School": "Organization", "Team": "Organization", "Community": "Organization",
        "Competition": "Event", "Hackathon": "Event", "Program": "Event", "Meeting": "Event",
        "Document": "Artifact", "Repository": "Artifact", "Product": "Artifact", "Paper": "Artifact",
        "Skill": "Tool", "Technology": "Tool", "Method": "Tool", "Language": "Tool", "Framework": "Tool",
        "Concept": "Topic", "Subject": "Topic",
        "Choice": "Decision", "Choiceevent": "Decision",
        "Value": "Principle", "Rule": "Principle", "Decisioncriterion": "Principle", "Criterion": "Principle",
        "Taste": "Preference", "Habit": "Preference",
        "Result": "Claim", "Resultclaim": "Claim", "Award": "Claim",
        "Story": "Episode", "Experience": "Episode",
        "Stylesample": "StyleSample", "Quote": "StyleSample",
    }
    for t in NODE_TYPES:
        if key.lower() == t.lower():
            return t, None
    if key in aliases:
        return aliases[key], label
    return "Topic", label


def normalize_relationship(label: str) -> tuple[str, str | None]:
    """Map a proposed relationship onto the core. Returns (type, original label or None)."""
    key = "_".join(p for p in "".join(c if c.isalnum() else " " for c in (label or "")).upper().split())
    if key in RELATIONSHIPS:
        return key, None
    return "RELATES_TO", label


def describe() -> str:
    """Human-readable schema, used in extraction prompts and docs."""
    lines = ["Node types:"]
    for t, spec in NODE_TYPES.items():
        lines.append(f"- {t}: {spec['about']} Properties: {', '.join(spec['slots'])}.")
    lines.append("\nRelationships (subject - object):")
    for r, d in RELATIONSHIPS.items():
        lines.append(f"- {r}: {d}")
    lines.append("\nModality (how we know):")
    for m, d in MODALITIES.items():
        lines.append(f"- {m}: {d}")
    return "\n".join(lines)
