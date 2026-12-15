"""One match, one model call. The model is asked to think out loud as a script, and its reasoning IS the live match:
tagged lines for the two advocates ([A], [B]) and for the judge of each category ([JUDGE n], ending in scores).
The parser below turns that stream into turns as it arrives, so viewers watch the match unfold. The scores are read
from the judge lines themselves, so the match does not depend on a final answer arriving.

Pure of I/O: the caller supplies the stream and decides where events and finished turns go.
Fairness: the model only ever sees "Candidate A" and "Candidate B", never a name."""
import re
from dataclasses import dataclass, field

QUOTE = re.compile(r"[“\"]([^”\"]{8,}?)[”\"]")
TAG = re.compile(r"^\s*(?:[*\-•>]+\s*)?\[\s*(A|B|JUDGE\s*(\d+))\s*\]\**\s*:?\s*", re.IGNORECASE)
SCORE = re.compile(r"A\s*[=:]\s*(\d+(?:\.\d+)?)\D{0,30}?B\s*[=:]\s*(\d+(?:\.\d+)?)", re.IGNORECASE)

SYSTEM = (
    "You are staging a live hiring match between Candidate A and Candidate B. Your REASONING is the live broadcast, so do "
    "NOT plan, restate the task or summarise the CVs: your very first words must be the first script line, and you think "
    "ONLY in script lines. Every line starts with a tag. [A] and [B] are the two advocates: one punchy sentence of at most "
    "22 words that quotes their own CV word for word inside “double quotes”; B answers A directly and concedes what is "
    "true. [JUDGE n] is the judge of category n: at most 18 words on what decided it, ending with scores such as "
    "A=7 B=5 (each 0 to 10). Script order, for each category in turn: {pairs}, then its [JUDGE n] line. Use only facts in "
    "the CVs. When the script is done, answer with ONE sentence of at most 25 words saying what decided the match "
    "overall. Do not name a winner."
)


JUDGE_SYSTEM = (
    "You judge two CVs against one selection criterion. The CVs are labelled Candidate A and Candidate B. Use only facts "
    "stated in the CVs. For each category write exactly one line: [JUDGE n], then at most 25 words of decisive evidence, "
    "quoting each CV word for word inside “double quotes” where you can, ending with scores such as A=7 B=5 (each 0 to 10). "
    "No preamble, no restating the task or the CVs, no other lines. After the last category write one line starting "
    "'Overall:' with at most 25 words on what decided the match. Do not name a winner."
)


def build_judge_prompt(criteria: str, categories: list["Category"], cv_first: str, cv_second: str) -> tuple[str, str]:
    """The compact single-call prompt. Everything that is the same in every match comes first (instructions, criteria,
    categories) so the server's prompt cache covers it; the two CVs come last."""
    cats = "\n".join(f"{i}. {c.name} (counts ×{c.weight:g}): {c.focus}" for i, c in enumerate(categories, 1))
    return JUDGE_SYSTEM, (f"Selection criterion: {criteria}\n\nCategories:\n{cats}\n\n"
                          f"Candidate A CV:\n{cv_first}\n\nCandidate B CV:\n{cv_second}")


def swap_labels(text: str) -> str:
    """Put a call that saw the CVs in swapped order back in the real candidates' terms."""
    flip = lambda x: "B" if x == "A" else "A"
    text = re.sub(r"\bCandidate ([AB])\b", lambda m: "Candidate " + flip(m.group(1)), text)
    return re.sub(r"\b([AB])(\s*=\s*\d)", lambda m: flip(m.group(1)) + m.group(2), text)


class EngineError(ValueError):
    """The match could not be scored; the message is safe to show."""


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip().casefold()


def _squash(t: str) -> str:
    """Letters and digits only, one space between words: so curly quotes, dashes and line breaks do not hide a match."""
    return re.sub(r"[^a-z0-9+#]+", " ", t.casefold()).strip()


def quotes_in(text: str) -> list[str]:
    """What the judge put inside double quotes, as checkable fragments. A quote with an ellipsis is checked piece by
    piece; text that is only the judge's own scoring (A=7, 'Candidate B') is not evidence and is not counted."""
    out = []
    for q in QUOTE.findall(text):
        if re.search(r"\bCandidate [AB]\b|\b[AB]\s*=\s*\d|Overall:", q):
            continue
        out += [f.strip() for f in re.split(r"\.{3,}|…", q) if len(f.strip()) >= 8]
    return out


def check_quotes(text: str, cv: str) -> tuple[int, int]:
    """(cited, found word for word in the CV). Fabricated evidence stays visible."""
    hay = _squash(cv)
    quotes = quotes_in(text)
    return len(quotes), sum(_squash(q) in hay for q in quotes)


@dataclass
class Category:
    id: str
    name: str
    focus: str
    weight: float


@dataclass
class Outcome:
    a_total: float
    b_total: float
    winner: str              # 'A' | 'B'
    scores: dict[str, tuple[float, float, str]] = field(default_factory=dict)   # category id -> (a, b, who won it)


def build_prompt(criteria: str, categories: list[Category], cv_a: str, cv_b: str, exchanges: int = 1) -> tuple[str, str]:
    pairs = "[A] then [B]" if exchanges <= 1 else "[A], [B], [A], [B]" if exchanges == 2 else "[A], [B], [A], [B], [A], [B]"
    cats = "\n".join(f"{i}. {c.name} (counts ×{c.weight:g}): {c.focus}" for i, c in enumerate(categories, 1))
    user = (f"Selection criterion: {criteria}\n\nCategories (each has its own judge):\n{cats}\n\n"
            f"Candidate A CV:\n{cv_a}\n\nCandidate B CV:\n{cv_b}")
    return SYSTEM.format(pairs=pairs), user


# ───────────────────────── reading the script as it streams ─────────────────────────
@dataclass
class Ev:
    kind: str                     # 'start' | 'delta' | 'end'
    seq: int
    speaker: str = ""             # 'A' | 'B' | 'judge' | 'commentator'
    category: int | None = None   # 0-based index into the categories
    text: str = ""
    scores: tuple[float, float] | None = None    # on a judge turn's 'end'


class ScriptParser:
    """Turns streamed reasoning into script turns. Text before the first tag is a short 'commentator' preface; a
    line without a tag continues the turn before it. Judge turns end by yielding their scores."""

    def __init__(self, n_categories: int):
        self.n = n_categories
        self.seq = 0
        self.cur: Ev | None = None
        self.cur_text = ""
        self.line = ""
        self.emitted = 0
        self.mode: str | None = None          # None (undecided) | 'tag' | 'text'
        self.judged = 0                       # judge lines seen so far: the category the advocates are on
        self.scores: dict[int, tuple[float, float]] = {}

    def _end(self, out: list[Ev]) -> None:
        if self.cur is None:
            return
        text = self.cur_text.strip()
        sc = None
        if self.cur.speaker == "judge" and self.cur.category is not None:
            m = SCORE.search(text)
            if m:
                sc = (min(10.0, float(m.group(1))), min(10.0, float(m.group(2))))
                self.scores[self.cur.category] = sc
        out.append(Ev("end", self.cur.seq, self.cur.speaker, self.cur.category, text, sc))
        self.cur, self.cur_text = None, ""

    def _start(self, out: list[Ev], speaker: str, category: int | None) -> None:
        self._end(out)
        self.seq += 1
        self.cur = Ev("start", self.seq, speaker, category)
        out.append(self.cur)

    def _tag(self, out: list[Ev], m: re.Match) -> None:
        who = m.group(1).upper()
        if who in ("A", "B"):
            self._start(out, who, min(self.judged, max(self.n - 1, 0)))
        else:
            cat = int(m.group(2)) - 1
            cat = cat if 0 <= cat < self.n else min(self.judged, max(self.n - 1, 0))
            self._start(out, "judge", cat)
            self.judged = cat + 1
        self.emitted = m.end()
        self.mode = "tag"

    def _decide(self, out: list[Ev]) -> None:
        stripped = self.line.lstrip(" \t*-•>")
        m = TAG.match(self.line)
        if m:
            self._tag(out, m)
        elif stripped and (not stripped.startswith("[") or "]" in stripped) and len(stripped) >= 3:
            if self.cur is None or (stripped.lower().startswith("overall") and self.cur.speaker != "commentator"):
                self._start(out, "commentator", None)       # the closing 'Overall:' line is its own turn
            self.mode, self.emitted = "text", 0

    def _flush(self, out: list[Ev]) -> None:
        if self.mode and self.cur is not None and len(self.line) > self.emitted:
            piece = self.line[self.emitted:]
            self.emitted = len(self.line)
            if self.mode == "tag" and not self.cur_text:      # the space after a tag is not part of what was said
                piece = piece.lstrip(" :*")
            if piece:
                self.cur_text += piece
                out.append(Ev("delta", self.cur.seq, text=piece))

    def feed(self, chunk: str) -> list[Ev]:
        out: list[Ev] = []
        for ch in chunk:
            if ch == "\n":
                self._flush(out)
                if self.mode and self.cur is not None:
                    self.cur_text += "\n"          # a following line without a tag continues this turn
                self.line, self.emitted, self.mode = "", 0, None
                continue
            self.line += ch
            if self.mode is None:
                self._decide(out)
        self._flush(out)
        return out

    def close(self) -> list[Ev]:
        out: list[Ev] = []
        self._flush(out)
        self._end(out)
        return out


def outcome(categories: list[Category], scores: dict[int, tuple[float, float]], seed_a_better: bool = True) -> Outcome:
    missing = [c.name for i, c in enumerate(categories) if i not in scores]
    if missing:
        raise EngineError("The judges did not score: " + ", ".join(missing))
    total_w = sum(c.weight for c in categories) or 1.0
    got = {c.id: (scores[i][0], scores[i][1], "A" if scores[i][0] > scores[i][1] else "B" if scores[i][1] > scores[i][0] else "tie")
           for i, c in enumerate(categories)}
    a_total = round(sum(got[c.id][0] * c.weight for c in categories) / total_w, 2)
    b_total = round(sum(got[c.id][1] * c.weight for c in categories) / total_w, 2)
    return Outcome(a_total, b_total, decide(a_total, b_total, [(g[0], g[1]) for g in got.values()], seed_a_better), got)


def decide(a_total: float, b_total: float, scores: list[tuple[float, float]], seed_a_better: bool) -> str:
    """Weighted total, then categories won, then the better seed: always an answer, always explainable."""
    if a_total != b_total:
        return "A" if a_total > b_total else "B"
    won_a, won_b = sum(a > b for a, b in scores), sum(b > a for a, b in scores)
    if won_a != won_b:
        return "A" if won_a > won_b else "B"
    return "A" if seed_a_better else "B"
