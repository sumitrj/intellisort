"""One match, played live. Two advocates argue for their CVs, category by category; a judge per category watches
and scores; a commentator opens and closes. Pure of I/O: the caller supplies how to stream text and where
events and finished turns go, so the whole match can be tested with a fake model.

Fairness: the advocates and judges only ever see "Candidate A" and "Candidate B", never a name."""
import re
from collections.abc import Callable
from dataclasses import dataclass, field

QUOTE = re.compile(r"[“\"]([^”\"]{8,}?)[”\"]")
SCORES = re.compile(r"SCORES:\s*A\s*=\s*(\d+(?:\.\d+)?)\s*,?\s*B\s*=\s*(\d+(?:\.\d+)?)", re.IGNORECASE)

ADVOCATE = (
    "You are the advocate for Candidate {me} in a live hiring tournament, arguing that Candidate {me} beats "
    "Candidate {other} in one category: \"{category}\" ({focus}). Be sharp, vivid and honest. Use ONLY facts from "
    "Candidate {me}'s CV below, and quote short pieces of it word for word inside “double quotes” as proof. "
    "Never invent anything. {reply}Write at most 110 words, in the first person plural (\"we\"), no headings."
)
JUDGE = (
    "You are the judge of the category \"{category}\" ({focus}) in a live hiring tournament, watching two "
    "advocates argue. Decide using only the evidence they gave and the selection criteria. A claim whose quote "
    "was not found in the CV counts against its candidate. In at most 80 words say what decided it. Then, on the "
    "last line, write exactly: SCORES: A=<0-10> B=<0-10>"
)
COMMENTATOR = ("You are a lively sports commentator at a hiring tournament. Speak in at most 45 words, plain "
               "spoken language, no headings. {task}")


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip().casefold()


def check_quotes(text: str, cv: str) -> tuple[int, int]:
    """(cited, found word for word in the CV). Fabricated evidence is visible and the judge is told."""
    quotes = [q for q in QUOTE.findall(text)]
    haystack = norm(cv)
    return len(quotes), sum(norm(q) in haystack for q in quotes)


def parse_scores(text: str) -> tuple[str, float, float] | None:
    m = SCORES.search(text)
    if not m:
        return None
    a, b = (max(0.0, min(10.0, float(x))) for x in m.groups())
    return text[:m.start()].strip(), a, b


@dataclass
class Category:
    id: str
    name: str
    focus: str
    weight: float


@dataclass
class Side:
    label: str     # "A" or "B"
    cv: str


@dataclass
class Outcome:
    a_total: float
    b_total: float
    winner: str              # 'A' | 'B'
    summary: str
    scores: dict[str, tuple[float, float, str]] = field(default_factory=dict)   # category id -> (a, b, winner)


def decide(a_total: float, b_total: float, scores: list[tuple[float, float]], seed_a_better: bool) -> str:
    """Weighted total, then categories won, then the better seed: always an answer, always explainable."""
    if a_total != b_total:
        return "A" if a_total > b_total else "B"
    won_a, won_b = sum(a > b for a, b in scores), sum(b > a for a, b in scores)
    if won_a != won_b:
        return "A" if won_a > won_b else "B"
    return "A" if seed_a_better else "B"


def play(a: Side, b: Side, criteria: str, categories: list[Category], exchanges: int, say: Callable[..., str],
         on_score: Callable[[str, float, float, str], None] | None = None, seed_a_better: bool = True) -> Outcome:
    """`say(speaker, category_id, system, user, max_tokens, cv=None) -> text` streams one turn to the viewers and
    records it; it is the only thing that touches the outside world."""
    names = ", ".join(c.name for c in categories)
    say("commentator", None, COMMENTATOR.format(task="Introduce the match: Candidate A against Candidate B. "
                                                     "Say what the judges will weigh. No spoilers."),
        f"Selection criteria: {criteria}\nCategories, each with its own judge: {names}.", 120)
    scores: dict[str, tuple[float, float, str]] = {}
    for c in categories:
        said: dict[str, list[str]] = {"A": [], "B": []}
        order = ["A", "B"] * exchanges
        for i, who in enumerate(order):
            me, other = (a, b) if who == "A" else (b, a)
            last = said[other.label][-1] if said[other.label] else None
            reply = (f"Candidate {other.label} just said: “{last}” Answer it directly: concede what is true, then press "
                     f"where they are weaker. " if last else "You speak first. Open with your strongest proof. ")
            system = ADVOCATE.format(me=me.label, other=other.label, category=c.name, focus=c.focus, reply=reply)
            user = f"Selection criteria: {criteria}\n\nCandidate {me.label}'s CV:\n{me.cv}"
            said[who].append(say(who, c.id, system, user, 230, cv=me.cv))
        evidence = []
        for side in (a, b):
            cited, found = check_quotes(" ".join(said[side.label]), side.cv)
            evidence.append(f"Candidate {side.label} cited {cited} quote(s); {found} found word for word in the CV"
                            + (f", {cited - found} NOT found." if cited > found else "."))
        transcript = "\n\n".join(f"Candidate {w}: " + " ".join(said[w]) for w in ("A", "B"))
        verdict = say("judge", c.id, JUDGE.format(category=c.name, focus=c.focus),
                      f"Selection criteria: {criteria}\n\n{transcript}\n\nEvidence check: " + " ".join(evidence), 200)
        parsed = parse_scores(verdict)
        if parsed is None:                 # the judge forgot the score line: ask again for the numbers only
            from sieve.llm import complete_json
            schema = {"type": "object", "additionalProperties": False, "required": ["a", "b"],
                      "properties": {"a": {"type": "number"}, "b": {"type": "number"}}}
            got = complete_json("Read a judge's deliberation and give the scores it implies, 0 to 10 each.",
                                verdict, schema, "scores", max_tokens=60)
            parsed = (verdict, max(0.0, min(10.0, got["a"])), max(0.0, min(10.0, got["b"])))
        _, sa, sb = parsed
        scores[c.id] = (sa, sb, "A" if sa > sb else "B" if sb > sa else "tie")
        if on_score:
            on_score(c.id, *scores[c.id])
    total_w = sum(c.weight for c in categories) or 1.0
    a_total = round(sum(scores[c.id][0] * c.weight for c in categories) / total_w, 2)
    b_total = round(sum(scores[c.id][1] * c.weight for c in categories) / total_w, 2)
    winner = decide(a_total, b_total, [(s[0], s[1]) for s in scores.values()], seed_a_better)
    summary = say("commentator", None, COMMENTATOR.format(
        task=f"Announce the result: Candidate {winner} wins {max(a_total, b_total)} to {min(a_total, b_total)}. "
             "Say in one breath what decided it."),
        "Category results: " + "; ".join(f"{c.name}: A {scores[c.id][0]:g}, B {scores[c.id][1]:g}" for c in categories), 120)
    return Outcome(a_total, b_total, winner, summary, scores)
