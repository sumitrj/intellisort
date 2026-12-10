"""Reading a CV that is longer than one model call can take: split it, read every part, merge what was found.
Nothing is dropped: every line of the CV is in at least one chunk, and every detail found in any chunk is kept."""
from dataclasses import dataclass


def split_chunks(text: str, limit: int, overlap: int = 500) -> list[str]:
    """Chunks of at most `limit` characters, cut between lines. Neighbouring chunks share about `overlap`
    characters so a role or sentence that straddles a cut is whole in at least one of them."""
    if len(text) <= limit:
        return [text]
    lines: list[str] = []
    for ln in text.splitlines(keepends=True):
        lines += [ln[i:i + limit] for i in range(0, len(ln), limit)] if len(ln) > limit else [ln]
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > limit and cur:
            chunks.append("".join(cur))
            carry, n = [], 0
            for prev in reversed(cur):                  # the tail of this chunk opens the next one
                if n + len(prev) > min(overlap, limit - len(ln)):
                    break
                carry.insert(0, prev)
                n += len(prev)
            cur, size = carry, n
        cur.append(ln)
        size += len(ln)
    if cur:
        chunks.append("".join(cur))
    return chunks


@dataclass
class Found:
    part: int            # which chunk (0-based, in CV order)
    value: object
    quote: str


def _same(a, b) -> bool:
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a).strip().casefold() == str(b).strip().casefold()


def _show(v) -> str:
    return ", ".join(map(str, v)) if isinstance(v, list) else str(v)


def merge(kind: str, found: list[Found]) -> tuple[object, str, str | None]:
    """One value per detail from everything found across the chunks: (value, evidence, note).

    A list detail (certifications, tools) is the union of every chunk's list. A single-valued detail takes the
    first one in CV order (summaries and current roles come first); if other chunks disagree, that is returned as a
    note so a person can see the alternatives instead of them being silently dropped."""
    found = sorted(found, key=lambda f: f.part)
    quotes: list[str] = []
    for f in found:
        if f.quote and f.quote not in quotes:
            quotes.append(f.quote)
    evidence = " … ".join(quotes[:4])
    if kind == "list":
        merged: list[str] = []
        for f in found:
            for item in (f.value if isinstance(f.value, list) else [f.value]):
                if item is not None and not any(_same(item, m) for m in merged):
                    merged.append(item)
        return merged, evidence, None
    first = found[0]
    others = [f for f in found[1:] if not _same(f.value, first.value)]
    note = None
    if others:
        seen: list[object] = []
        for f in others:
            if not any(_same(f.value, s) for s in seen):
                seen.append(f.value)
        note = "other values found elsewhere in the CV: " + "; ".join(_show(v) for v in seen)
    return first.value, first.quote or evidence, note


def part_label(i: int, n: int) -> str:
    return f"part {i + 1} of {n}"

