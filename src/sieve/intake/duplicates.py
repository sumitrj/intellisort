"""Duplicate detection inside one position's pool. Suggest only: a person decides, and every merge is undoable.

Signals: same email, same phone, near-identical CV text (strong); same name (medium); similar file name (weak).
A pair is suggested when there is a strong signal, or a name match backed by a weak/text signal.
A name alone is not enough: namesakes exist."""
import re
from itertools import combinations
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.intake.read import phone_of
from sieve.services import service_for

TEXT_STRONG = 0.85   # word-set similarity of the two CVs
TEXT_SUPPORT = 0.5


class DuplicateError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


def _name_tokens(name: str | None) -> frozenset[str]:
    return frozenset(t for t in re.sub(r"[^a-z\s]", " ", (name or "").casefold()).split() if len(t) > 1)


def _stem(path: str) -> str:
    stem = re.sub(r"\.[a-z0-9]+$", "", path.rsplit("/", 1)[-1].casefold())
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(r"\(\d+\)|\b(?:copy|final|resume|cv|v\d+|\d+)\b", " ", stem)
    return re.sub(r"[^a-z]", "", stem)


def _words(markdown: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z0-9]{3,}", markdown.casefold()))


def compare(x: dict, y: dict) -> tuple[str, list[str]] | None:
    reasons, strong = [], False
    if x["email"] and x["email"] == y["email"]:
        reasons.append("Same email address"); strong = True
    if x["phone"] and x["phone"] == y["phone"]:
        reasons.append("Same phone number"); strong = True
    union = len(x["words"] | y["words"])
    sim = len(x["words"] & y["words"]) / union if union else 0.0
    if sim >= TEXT_STRONG:
        reasons.append(f"CV text is {round(sim * 100)}% the same"); strong = True
    nx, ny = x["name_tokens"], y["name_tokens"]
    same_name = len(nx) >= 2 and len(ny) >= 2 and (nx <= ny or ny <= nx)
    if same_name:
        reasons.append("Same name")
    same_file = len(x["stem"]) >= 4 and x["stem"] == y["stem"]
    if same_file:
        reasons.append("Similar file name")
    if strong:
        return "likely", reasons
    if same_name and (same_file or sim >= TEXT_SUPPORT):
        return "possible", reasons
    return None


def _pool(session: Session, role_id) -> list[dict]:
    rows = session.execute(text(
        "select c.id as cid, cv.name, cv.email, cv.phone, dv.filepath, dv.markdown, dv.created_at "
        "from application a join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
        "where a.role_id=:r and a.status <> 'duplicate'"), {"r": role_id}).all()
    return [{"cid": r.cid, "name": r.name, "email": (r.email or "").lower() or None,
             "phone": r.phone or phone_of(r.markdown or ""), "file": r.filepath, "at": r.created_at,
             "name_tokens": _name_tokens(r.name), "stem": _stem(r.filepath), "words": _words(r.markdown or "")}
            for r in rows]


def detect(session: Session, actor, role_id) -> int:
    """Finds new suspected pairs. Decided pairs ('separate', 'merged') are never reopened. Returns new count."""
    pairs = service_for("duplicate_pair", session, actor)
    known = {(str(p.candidate_a), str(p.candidate_b)): p for p in pairs.list(role_id=role_id)}
    new = 0
    for x, y in combinations(_pool(session, role_id), 2):
        a, b = sorted((x, y), key=lambda c: str(c["cid"]))
        hit = compare(a, b)
        key = (str(a["cid"]), str(b["cid"]))
        if hit is None or (key in known and known[key].status != "open"):
            continue
        confidence, reasons = hit
        if key in known:
            pairs.update(known[key].id, confidence=confidence, reasons=reasons)
        else:
            pairs.create(role_id=role_id, candidate_a=a["cid"], candidate_b=b["cid"], confidence=confidence,
                         reasons=reasons)
            new += 1
    return new


def _side(session, cid) -> dict:
    r = session.execute(text(
        "select cv.name, cv.email, dv.filepath from candidate c "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version where c.id=:c"),
        {"c": cid}).one()
    return {"candidate_id": str(cid), "name": r.name or r.filepath, "email": r.email, "file": r.filepath}


def listing(session: Session, actor, role_id) -> dict:
    pairs = service_for("duplicate_pair", session, actor).list(role_id=role_id)
    visible = {c["cid"] for c in _pool(session, role_id)}   # a candidate already merged away is not asked about again
    out = {"open": [], "merged": []}
    for p in sorted(pairs, key=lambda p: (p.confidence != "likely", str(p.id))):
        if p.status == "separate" or (p.status == "open" and not {p.candidate_a, p.candidate_b} <= visible):
            continue
        item = {"id": str(p.id), "confidence": p.confidence, "reasons": p.reasons,
                "a": _side(session, p.candidate_a), "b": _side(session, p.candidate_b),
                "winner_id": str(p.winner_id) if p.winner_id else None}
        out["open" if p.status == "open" else "merged"].append(item)
    return out


def _open_pair(session, actor, pair_id):
    pair = service_for("duplicate_pair", session, actor).get(pair_id)
    if pair is None:
        raise DuplicateError("Duplicate suggestion not found.")
    return pair


def merge(session: Session, actor, pair_id, keep: str | None) -> None:
    """Same person: `keep` stays in the pool, the other is hidden as a duplicate. Undoable."""
    s = lambda t: service_for(t, session, actor)
    pair = _open_pair(session, actor, pair_id)
    if pair.status != "open":
        raise DuplicateError("This suggestion was already decided.")
    ids = {str(pair.candidate_a): pair.candidate_a, str(pair.candidate_b): pair.candidate_b}
    if keep not in ids:
        raise DuplicateError("Choose which of the two candidates to keep.")
    winner = ids[keep]
    loser = next(v for k, v in ids.items() if k != keep)
    prior = {}
    for app in s("application").list(candidate_id=loser):
        if app.status != "duplicate":
            prior[str(app.id)] = app.status
            s("application").update(app.id, status="duplicate")
    cv = s("candidate_version").latest(loser)
    s("candidate_version").create(loser, name=cv.name, email=cv.email, phone=cv.phone, merged_into=winner)
    s("duplicate_pair").update(pair.id, status="merged", winner_id=winner, detail={"prior": prior},
                               decided_by=actor, decided_at=text("now()"))


def separate(session: Session, actor, pair_id) -> None:
    """Different people: never suggested again."""
    pair = _open_pair(session, actor, pair_id)
    if pair.status != "open":
        raise DuplicateError("This suggestion was already decided.")
    service_for("duplicate_pair", session, actor).update(pair.id, status="separate", decided_by=actor,
                                                         decided_at=text("now()"))


def undo(session: Session, actor, pair_id) -> None:
    s = lambda t: service_for(t, session, actor)
    pair = _open_pair(session, actor, pair_id)
    if pair.status != "merged":
        raise DuplicateError("Only a merge can be undone.")
    loser = pair.candidate_b if pair.winner_id == pair.candidate_a else pair.candidate_a
    for app_id, status in (pair.detail or {}).get("prior", {}).items():
        s("application").update(UUID(app_id), status=status)
    cv = s("candidate_version").latest(loser)
    s("candidate_version").create(loser, name=cv.name, email=cv.email, phone=cv.phone, merged_into=None)
    s("duplicate_pair").update(pair.id, status="open", winner_id=None, detail={}, decided_by=None, decided_at=None)
