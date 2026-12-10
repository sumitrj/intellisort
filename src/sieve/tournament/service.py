"""Tournaments: a user-written (or AI-suggested) criterion, categories each with a judge, candidates meeting in
live matches that can run side by side. The user's judgement of a match is feedback that revises the criteria
as a new version (AI proposes, the person decides). Everything is stamped with who and when."""
import json
import math
import re
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor

from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.config import get_settings
from sieve.db import get_engine
from sieve.intake.extract import fit_to_context
from sieve.llm import complete_json, stream_text
from sieve.ranking import service as ranking
from sieve.services import service_for
from sieve.tournament import engine
from sieve.tournament.bus import bus

MAX_ENTRANTS, MAX_CATEGORIES = 16, 8
PROTECTED = re.compile(
    r"\b(ages?|aged|young(?:er)?|old(?:er)?|gender|sex|male|female|religio\w*|ethnic\w*|race|racial|caste|marital|"
    r"married|pregnan\w*|nationalit\w*|disabilit\w*|sexual\w*|native speakers?)\b", re.IGNORECASE)


class TournamentError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


_coordinator = ThreadPoolExecutor(max_workers=4)
_matches: ThreadPoolExecutor | None = None
_active: dict[str, Future] = {}


def _pool() -> ThreadPoolExecutor:
    global _matches
    if _matches is None:   # one shared pool: matches of every tournament queue for the model's slots
        _matches = ThreadPoolExecutor(max_workers=get_settings().tournament_concurrency)
    return _matches


def is_running(tid) -> bool:
    f = _active.get(str(tid))
    return bool(f and not f.done())


# ───────────────────────── helpers ─────────────────────────
def _people(session, app_ids) -> dict:
    rows = session.execute(text(
        "select a.id, coalesce(cv.name, dv.filepath) as name, dv.markdown from application a "
        "join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version where a.id = any(:ids)"),
        {"ids": list(app_ids)}).all()
    return {str(r.id): {"name": r.name, "cv": r.markdown or ""} for r in rows}


def _jd(session, actor, role_id) -> str:
    role = service_for("role", session, actor).get(role_id)
    return service_for("jd_version", session, actor).latest(role.id).body


def _check_fair(*texts: str) -> None:
    hit = PROTECTED.search(" ".join(texts))
    if hit:   # whole words only: "manages" and "engagement" are fine, "age" is not
        raise TournamentError(f"Criteria must be about the job, not the person. \"{hit.group(0)}\" is not allowed here.")


# ───────────────────────── AI suggestions (nothing is saved) ─────────────────────────
def suggest_criteria(session, actor, role_id, app_ids: list[str]) -> str:
    people = _people(session, app_ids)
    digest = "\n\n".join(f"Candidate {chr(65 + i)}: {p['cv'][:700]}" for i, p in enumerate(people.values()))
    schema = {"type": "object", "additionalProperties": False, "required": ["criteria"],
              "properties": {"criteria": {"type": "string"}}}
    out = complete_json(
        "You help a recruiter decide between CVs. Write ONE short paragraph (at most 60 words) stating what should "
        "decide who is the better hire for this job, based on the job description and what actually differs between "
        "these CVs. Job-related only: never age, gender, religion, ethnicity, nationality or similar.",
        f"Job description:\n{_jd(session, actor, role_id)}\n\n{digest}", schema, "criteria", max_tokens=250)
    return out["criteria"].strip()


def suggest_categories(session, actor, role_id, criteria: str) -> list[dict]:
    schema = {"type": "object", "additionalProperties": False, "required": ["categories"], "properties": {
        "categories": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                  "required": ["name", "focus", "weight"],
                                                  "properties": {"name": {"type": "string"}, "focus": {"type": "string"},
                                                                 "weight": {"type": "number"}}}}}}
    out = complete_json(
        "Split a selection criterion into 4 or 5 judged categories. Each has a short name (1-3 words), a one-sentence "
        "'focus' saying what its judge looks for in a CV, and a weight from 1 (minor) to 3 (decisive). Job-related only.",
        f"Job description:\n{_jd(session, actor, role_id)}\n\nSelection criterion:\n{criteria}", schema, "categories",
        max_tokens=600)
    return [{"name": c["name"].strip(), "focus": c["focus"].strip(), "weight": max(1.0, min(3.0, float(c["weight"])))}
            for c in out["categories"]][:MAX_CATEGORIES]


# ───────────────────────── create ─────────────────────────
def _write_categories(s, tid, version, categories):
    for i, c in enumerate(categories):
        s("tournament_category").create(tournament_id=tid, version=version, position=i, name=c["name"].strip(),
                                        focus=c["focus"].strip(), weight=float(c.get("weight") or 1))


def create(session: Session, actor, role_id, name: str | None, criteria: str, categories: list[dict],
           app_ids: list[str], exchanges: int = 1) -> str:
    s = lambda t: service_for(t, session, actor)
    app_ids = list(dict.fromkeys(app_ids))
    if not 2 <= len(app_ids) <= MAX_ENTRANTS:
        raise TournamentError(f"Choose between 2 and {MAX_ENTRANTS} candidates.")
    if not criteria.strip():
        raise TournamentError("Say what should decide between the CVs.")
    if not 1 <= len(categories) <= MAX_CATEGORIES:
        raise TournamentError(f"Use between 1 and {MAX_CATEGORIES} categories.")
    _check_fair(criteria, *[c["name"] + " " + c["focus"] for c in categories])
    people = _people(session, app_ids)
    if set(people) != set(map(str, app_ids)):
        raise TournamentError("Some chosen candidates are not available.")
    rank = {r["application_id"]: r["rank"] for r in ranking.ranking(session, actor, role_id)["rows"]} \
        if service_for("role", session, actor).get(role_id).current_lens_id else {}
    order = sorted(app_ids, key=lambda a: (rank.get(str(a), 10**6), people[str(a)]["name"].casefold()))
    t = s("tournament").create(role_id=role_id, name=(name or "").strip() or " vs ".join(
        people[str(a)]["name"].split()[0] for a in order[:2]) + (" and more" if len(order) > 2 else ""),
        criteria=criteria.strip(), exchanges=exchanges, status="draft", created_by=actor)
    s("tournament_criteria_version").create(t.id, criteria=criteria.strip(), note="created", created_by=actor)
    _write_categories(s, t.id, 1, categories)
    for seed, a in enumerate(order, 1):
        s("tournament_entrant").create(tournament_id=t.id, application_id=a, seed=seed)
    return str(t.id)


# ───────────────────────── running ─────────────────────────
def seed_order(n: int) -> list[int]:
    """Standard bracket order for the next power of two: 1 meets the last seed, 2 the second to last, and so on."""
    size = 1 << max(1, math.ceil(math.log2(n)))
    seeds = [1]
    while len(seeds) < size:
        seeds = [x for s in seeds for x in (s, 2 * len(seeds) + 1 - s)]
    return seeds


def round_label(rnd: int, total: int) -> str:
    return {0: "Final", 1: "Semi-final", 2: "Quarter-final"}.get(total - rnd, f"Round {rnd}")


def start(session: Session, actor, tid) -> dict:
    """Starts (or resumes) a tournament. Finished matches are kept; unfinished ones are played again."""
    t = service_for("tournament", session, actor).get(tid)
    if t is None:
        raise TournamentError("Tournament not found.")
    if t.status == "done":
        raise TournamentError("This tournament is already finished.")
    if is_running(tid):
        raise TournamentError("This tournament is already running.")
    service_for("tournament", session, actor).update(tid, status="running")
    session.commit()
    bus.publish(str(tid), {"type": "tournament", "status": "running"})
    _active[str(tid)] = _coordinator.submit(_run, str(tid), actor)
    return {"status": "running"}


def _run(tid: str, actor) -> None:
    try:
        with Session(get_engine()) as ses:
            entrants = [str(e.application_id) for e in sorted(
                service_for("tournament_entrant", ses, actor).list(tournament_id=tid), key=lambda e: e.seed)]
        by_seed = {i + 1: a for i, a in enumerate(entrants)}
        slots: list[str | None] = [by_seed.get(sd) for sd in seed_order(len(entrants))]
        total = int(math.log2(len(slots)))
        champion = None
        for rnd in range(1, total + 1):
            futures, nxt = [], []
            for slot in range(len(slots) // 2):
                a, b = slots[2 * slot], slots[2 * slot + 1]
                if a is None or b is None:                       # a bye: the seed goes straight through
                    nxt.append(a or b)
                    continue
                mid = _match_row(tid, actor, rnd, slot, round_label(rnd, total), a, b)
                nxt.append(("match", mid))
                futures.append(_pool().submit(_play_match, tid, actor, mid))
            for f in futures:
                f.result()
            slots = [_winner_of(x, actor) if isinstance(x, tuple) else x for x in nxt]
            if any(x is None for x in slots):
                raise TournamentError("A match did not finish; start the tournament again to retry it.")
            champion = slots[0] if len(slots) == 1 else None
        _finish(tid, actor, "done", champion)
    except Exception:  # noqa: BLE001
        _finish(tid, actor, "failed", None)


def _match_row(tid, actor, rnd, slot, label, a, b) -> str:
    with Session(get_engine()) as ses:
        s = service_for("tournament_match", ses, actor)
        found = s.list(tournament_id=tid, round=rnd, slot=slot)
        m = found[0] if found else s.create(tournament_id=tid, round=rnd, slot=slot, label=label,
                                            a_application_id=a, b_application_id=b)
        ses.commit()
        return str(m.id)


def _winner_of(ref, actor) -> str | None:
    with Session(get_engine()) as ses:
        m = service_for("tournament_match", ses, actor).get(ref[1])
        return str(m.winner_application_id) if m.state == "done" and m.winner_application_id else None


def _finish(tid, actor, status, champion) -> None:
    with Session(get_engine()) as ses:
        service_for("tournament", ses, actor).update(tid, status=status, winner_application_id=champion,
                                                     finished_at=text("now()") if status == "done" else None)
        ses.commit()
    bus.publish(str(tid), {"type": "tournament", "status": status, "winner_application_id": champion})


def _batched(chunks, every_chars=60, every_secs=0.15):
    """Groups streamed pieces so viewers get smooth updates without one message per token."""
    buf, last = "", time.monotonic()
    for c in chunks:
        buf += c
        if len(buf) >= every_chars or time.monotonic() - last >= every_secs:
            yield buf
            buf, last = "", time.monotonic()
    if buf:
        yield buf


def _play_match(tid: str, actor, mid: str) -> None:
    cfg = get_settings()
    try:
        with Session(get_engine()) as ses:
            s = lambda t: service_for(t, ses, actor)
            m, t = s("tournament_match").get(mid), s("tournament").get(tid)
            for tbl, col in (("tournament_score", "match_id"), ("tournament_turn", "match_id")):   # a retry starts clean
                ses.execute(text(f"delete from {tbl} where {col}=:m"), {"m": mid})
            version = t.criteria_version
            cats = [engine.Category(str(c.id), c.name, c.focus, c.weight) for c in sorted(
                s("tournament_category").list(tournament_id=tid, version=version), key=lambda c: c.position)]
            criteria = s("tournament_criteria_version").list(tournament_id=tid, version=version)[0].criteria
            people = _people(ses, [m.a_application_id, m.b_application_id])
            seeds = {str(e.application_id): e.seed for e in s("tournament_entrant").list(tournament_id=tid)}
            a_id, b_id, exchanges = str(m.a_application_id), str(m.b_application_id), t.exchanges
            s("tournament_match").update(mid, state="live", criteria_version=version, started_at=text("now()"),
                                         error=None)
            ses.commit()
        bus.publish(tid, {"type": "match", "match": {"id": mid, "state": "live", "criteria_version": version}})
        cv = {k: fit_to_context(v["cv"])[0][:cfg.tournament_cv_chars] for k, v in people.items()}
        seq = [0]

        def say(speaker, category_id, system, user, max_tokens, cv=None):
            seq[0] += 1
            turn = {"id": str(uuid.uuid4()), "match_id": mid, "seq": seq[0], "speaker": speaker,
                    "category_id": category_id}
            bus.publish(tid, {"type": "turn_start", "turn": turn})
            out = ""
            for piece in _batched(stream_text(system, user, max_tokens)):
                out += piece
                bus.publish(tid, {"type": "delta", "turn_id": turn["id"], "text": piece})
            out = out.strip()
            total, found = engine.check_quotes(out, cv) if cv and speaker in ("A", "B") else (0, 0)
            with Session(get_engine()) as ses:
                service_for("tournament_turn", ses, actor).create(
                    id=turn["id"], match_id=mid, seq=seq[0], category_id=category_id, speaker=speaker, text=out,
                    quotes_total=total, quotes_verified=found)
                ses.commit()
            bus.publish(tid, {"type": "turn_end", "turn": {**turn, "text": out, "quotes_total": total,
                                                           "quotes_verified": found}})
            return out

        def on_score(category_id, a, b, winner):
            with Session(get_engine()) as ses:
                service_for("tournament_score", ses, actor).create(match_id=mid, category_id=category_id, a_score=a,
                                                                   b_score=b, winner=winner)
                ses.commit()
            bus.publish(tid, {"type": "score", "match_id": mid, "category_id": category_id, "a": a, "b": b,
                              "winner": winner})

        out = engine.play(engine.Side("A", cv[a_id]), engine.Side("B", cv[b_id]), criteria, cats, exchanges, say,
                          on_score, seed_a_better=seeds[a_id] < seeds[b_id])
        win_id = a_id if out.winner == "A" else b_id
        with Session(get_engine()) as ses:
            service_for("tournament_match", ses, actor).update(
                mid, state="done", winner_application_id=win_id, a_total=out.a_total, b_total=out.b_total,
                summary=out.summary, finished_at=text("now()"))
            ses.commit()
        bus.publish(tid, {"type": "match", "match": {"id": mid, "state": "done", "winner_application_id": win_id,
                                                     "a_total": out.a_total, "b_total": out.b_total,
                                                     "summary": out.summary}})
    except Exception as e:  # noqa: BLE001  one failed match must not hide the others
        with Session(get_engine()) as ses:
            service_for("tournament_match", ses, actor).update(mid, state="failed", error=str(e)[:300])
            ses.commit()
        bus.publish(tid, {"type": "match", "match": {"id": mid, "state": "failed", "error": str(e)[:300]}})


# ───────────────────────── reading ─────────────────────────
def listing(session, actor, role_id) -> list[dict]:
    rows = session.execute(text(
        "select t.id, t.name, t.status, t.created_at, u.name as by, t.criteria_version, "
        "(select count(*) from tournament_entrant e where e.tournament_id=t.id) as entrants, "
        "(select count(*) from tournament_match m where m.tournament_id=t.id and m.state='done') as played "
        "from tournament t left join app_user u on u.id=t.created_by where t.role_id=:r order by t.created_at desc"),
        {"r": role_id}).all()
    return [{"id": str(r.id), "name": r.name, "status": "interrupted" if r.status == "running" and not is_running(r.id)
             else r.status, "at": r.created_at, "by": r.by or "unknown", "criteria_version": r.criteria_version,
             "entrants": r.entrants, "played": r.played} for r in rows]


def _row(o):
    return {c.name: getattr(o, c.name) for c in o.__table__.columns}


def snapshot(session, actor, tid) -> dict:
    s = lambda t: service_for(t, session, actor)
    t = s("tournament").get(tid)
    if t is None:
        raise TournamentError("Tournament not found.")
    entrants = s("tournament_entrant").list(tournament_id=tid)
    people = _people(session, [e.application_id for e in entrants])
    ranks = {r["application_id"]: r for r in ranking.ranking(session, actor, t.role_id)["rows"]} \
        if service_for("role", session, actor).get(t.role_id).current_lens_id else {}
    users = {str(u.id): u.name for u in s("app_user").list()}
    cats: dict[int, list] = {}
    for c in sorted(s("tournament_category").list(tournament_id=tid), key=lambda c: (c.version, c.position)):
        cats.setdefault(c.version, []).append({"id": str(c.id), "name": c.name, "focus": c.focus, "weight": c.weight})
    matches = []
    for m in sorted(s("tournament_match").list(tournament_id=tid), key=lambda m: (m.round, m.slot)):
        d = _row(m)
        d["a"], d["b"] = ({"application_id": str(x), "name": people[str(x)]["name"]}
                          for x in (m.a_application_id, m.b_application_id))
        d["scores"] = {str(sc.category_id): {"a": sc.a_score, "b": sc.b_score, "winner": sc.winner}
                       for sc in s("tournament_score").list(match_id=m.id)}
        d["turns"] = [{"id": str(x.id), "seq": x.seq, "speaker": x.speaker,
                       "category_id": str(x.category_id) if x.category_id else None, "text": x.text,
                       "quotes_total": x.quotes_total, "quotes_verified": x.quotes_verified}
                      for x in sorted(s("tournament_turn").list(match_id=m.id), key=lambda x: x.seq)]
        d["judgements"] = [{"id": str(j.id), "category_id": str(j.category_id) if j.category_id else None,
                            "pick": j.pick, "note": j.note, "by": users.get(str(j.user_id), "unknown"),
                            "at": j.created_at, "applied_in_version": j.applied_in_version}
                           for j in sorted(s("tournament_judgement").list(match_id=m.id), key=lambda j: j.created_at)]
        for k in ("id", "tournament_id", "a_application_id", "b_application_id", "winner_application_id"):
            d[k] = str(d[k]) if d[k] else None
        matches.append(d)
    versions = [{"version": v.version, "criteria": v.criteria, "note": v.note, "by": users.get(str(v.created_by), "unknown"),
                 "at": v.created_at} for v in sorted(s("tournament_criteria_version").list(tournament_id=tid),
                                                      key=lambda v: v.version)]
    tid_s = str(tid)
    return {"tournament": {"id": tid_s, "name": t.name, "criteria": t.criteria, "criteria_version": t.criteria_version,
                           "exchanges": t.exchanges, "winner_application_id": str(t.winner_application_id) if t.winner_application_id else None,
                           "status": "interrupted" if t.status == "running" and not is_running(tid) else t.status,
                           "by": users.get(str(t.created_by), "unknown"), "at": t.created_at},
            "categories": cats, "versions": versions,
            "entrants": [{"application_id": str(e.application_id), "name": people[str(e.application_id)]["name"],
                          "seed": e.seed, "rank": (ranks.get(str(e.application_id)) or {}).get("rank"),
                          "tier": (ranks.get(str(e.application_id)) or {}).get("tier")}
                         for e in sorted(entrants, key=lambda e: e.seed)],
            "matches": matches, "live": bus.live_turns(tid_s), "seq": bus.seq(tid_s)}


def events(tid: str, after: int):
    """Server-sent events for one tournament: yields dicts until it finishes (or the viewer leaves)."""
    while True:
        batch = bus.wait(tid, after)
        for e in batch:
            after = e["seq"]
            yield e
        if any(e["type"] == "tournament" and e["status"] in ("done", "failed") for e in batch) or \
                (not batch and not is_running(tid) and not bus.seq(tid)):
            yield {"type": "end", "seq": after + 1}
            return
        if not batch:
            yield {"type": "ping", "seq": after}


# ───────────────────────── the user's judgement -> criteria ─────────────────────────
def judge(session: Session, actor, match_id, pick: str, note: str | None, category_id: str | None) -> dict:
    """The person's verdict on a finished match (overall, or on one category): who they would pick, and why."""
    s = lambda t: service_for(t, session, actor)
    m = s("tournament_match").get(match_id)
    if m is None or m.state != "done":
        raise TournamentError("You can judge a match once it has finished.")
    if pick not in ("A", "B", "tie"):
        raise TournamentError("Pick A, B or tie.")
    if category_id and not session.execute(text(
            "select 1 from tournament_category where id=:c and tournament_id=:t"), {"c": category_id, "t": m.tournament_id}).first():
        raise TournamentError("That category is not part of this tournament.")
    j = s("tournament_judgement").create(match_id=match_id, category_id=category_id or None, pick=pick,
                                         note=(note or "").strip() or None, user_id=actor)
    bus.publish(str(m.tournament_id), {"type": "judgement", "judgement": {
        "id": str(j.id), "match_id": str(match_id), "category_id": category_id, "pick": pick,
        "note": j.note, "applied_in_version": None}})
    return {"id": str(j.id)}


def _feedback(session, tid) -> list[dict]:
    rows = session.execute(text(
        "select j.id, j.pick, j.note, j.category_id, c.name as category, m.label, m.a_total, m.b_total, m.id as mid, "
        "m.winner_application_id, m.a_application_id from tournament_judgement j "
        "join tournament_match m on m.id=j.match_id left join tournament_category c on c.id=j.category_id "
        "where m.tournament_id=:t and j.applied_in_version is null order by j.created_at"), {"t": tid}).all()
    out = []
    for r in rows:
        ai = {}
        if r.category_id:
            sc = session.execute(text("select a_score, b_score, winner from tournament_score where match_id=:m and category_id=:c"),
                                 {"m": r.mid, "c": r.category_id}).first()
            ai = {"ai_picked": sc.winner if sc else None, "ai_scores": f"A {sc.a_score:g}, B {sc.b_score:g}" if sc else None}
        else:
            ai = {"ai_picked": "A" if r.winner_application_id == r.a_application_id else "B",
                  "ai_scores": f"A {r.a_total:g}, B {r.b_total:g}"}
        out.append({"id": str(r.id), "match": r.label, "scope": r.category or "overall", "person_picked": r.pick,
                    "note": r.note, **ai})
    return out


def propose_revision(session, actor, tid) -> dict:
    """AI suggests how the criteria should change in light of the person's judgements. Nothing is saved."""
    s = lambda t: service_for(t, session, actor)
    t = s("tournament").get(tid)
    fb = _feedback(session, tid)
    if not fb:
        raise TournamentError("Judge a finished match first. Your judgements are what the criteria learn from.")
    cats = [{"name": c.name, "focus": c.focus, "weight": c.weight} for c in sorted(
        s("tournament_category").list(tournament_id=tid, version=t.criteria_version), key=lambda c: c.position)]
    schema = {"type": "object", "additionalProperties": False, "required": ["rationale", "criteria", "categories"],
              "properties": {"rationale": {"type": "string"}, "criteria": {"type": "string"}, "categories": {
                  "type": "array", "items": {"type": "object", "additionalProperties": False,
                                             "required": ["name", "focus", "weight"],
                                             "properties": {"name": {"type": "string"}, "focus": {"type": "string"},
                                                            "weight": {"type": "number"}}}}}}
    out = complete_json(
        "A recruiter judged tournament matches between CVs and disagreed with, or added to, what the AI judges "
        "decided. Revise the selection criteria and its categories (names, what each judge looks for, weights 1-3) so "
        "future judges would reach the recruiter's view. Change only what the feedback supports and keep the rest "
        "as it is. Job-related only: never age, gender, religion, ethnicity, nationality or similar. In "
        "'rationale' say in two sentences what you changed and why.",
        json.dumps({"criteria": t.criteria, "categories": cats, "feedback": fb}, indent=1), schema, "revision",
        max_tokens=900)
    cats_new = [{"name": c["name"].strip(), "focus": c["focus"].strip(), "weight": max(1.0, min(3.0, float(c["weight"])))}
                for c in out["categories"]][:MAX_CATEGORIES]
    return {"rationale": out["rationale"].strip(), "criteria": out["criteria"].strip(), "categories": cats_new,
            "from": {"criteria": t.criteria, "categories": cats, "version": t.criteria_version}, "feedback": fb}


def apply_revision(session: Session, actor, tid, criteria: str, categories: list[dict], note: str | None) -> dict:
    """The update operation: a new criteria version, owned by the person who accepted it. Matches already played
    keep the version they were judged under; matches that have not started use the new one."""
    s = lambda t: service_for(t, session, actor)
    t = s("tournament").get(tid)
    if t is None:
        raise TournamentError("Tournament not found.")
    if not criteria.strip() or not 1 <= len(categories) <= MAX_CATEGORIES:
        raise TournamentError(f"Give the criteria and between 1 and {MAX_CATEGORIES} categories.")
    _check_fair(criteria, *[c["name"] + " " + c["focus"] for c in categories])
    version = t.criteria_version + 1
    s("tournament_criteria_version").create(tid, criteria=criteria.strip(), note=(note or "revised from judgement").strip(),
                                            created_by=actor)
    _write_categories(s, tid, version, categories)
    s("tournament").update(tid, criteria=criteria.strip(), criteria_version=version)
    n = session.execute(text(
        "update tournament_judgement set applied_in_version=:v where applied_in_version is null and match_id in "
        "(select id from tournament_match where tournament_id=:t)"), {"v": version, "t": tid}).rowcount
    session.commit()
    bus.publish(str(tid), {"type": "criteria", "version": version})
    return {"version": version, "judgements_applied": n}

