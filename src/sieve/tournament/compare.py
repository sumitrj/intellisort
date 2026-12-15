"""Compare: a true ranking of any set of candidates, built from pairwise matches that are cached.

A match is reusable by any later comparison with the same criteria fingerprint and the same CVs. So:
  * ask for a set that was already played (say, after a tournament): the ranking is preloaded, nothing runs;
  * ask for a different set (more or fewer candidates): the pairs that were played are reused, and only the
    missing, most informative pairs are played, live, until the order is settled or the match budget is spent.
The ranking itself is fitted by sieve.tournament.standings (Bradley-Terry with uncertainty)."""
import uuid

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.config import get_settings
from sieve.db import get_engine
from sieve.services import service_for
from sieve.tournament import service as T
from sieve.tournament import standings as st
from sieve.tournament.bus import bus


# ───────────────────────── the cache ─────────────────────────
def cached_matches(session, role_id, chash: str, people: dict) -> dict[frozenset, dict]:
    """Finished matches of this position with this fingerprint between these candidates, with the CVs unchanged
    since. One per pair: the newest."""
    rows = session.execute(text(
        "select m.id, m.a_application_id as a, m.b_application_id as b, m.a_total, m.b_total, m.a_doc_hash, m.b_doc_hash "
        "from tournament_match m join tournament t on t.id=m.tournament_id "
        "where t.role_id=:r and m.criteria_hash=:h and m.state='done' and m.a_total is not null "
        "and m.a_application_id = any(:ids) and m.b_application_id = any(:ids) order by m.finished_at desc"),
        {"r": role_id, "h": chash, "ids": [uuid.UUID(i) for i in people]}).all()
    out: dict[frozenset, dict] = {}
    for r in rows:
        a, b = str(r.a), str(r.b)
        if people[a]["hash"] == r.a_doc_hash and people[b]["hash"] == r.b_doc_hash:
            out.setdefault(frozenset((a, b)), {"id": str(r.id), "a": a, "b": b, "a_total": r.a_total, "b_total": r.b_total})
    return out


def matches_of(session, tid, live: bool = False) -> list[dict]:
    """Everything a comparison stands on: matches it played plus matches it borrowed from the cache. With live=True
    a match still being judged counts too, on the categories scored so far (a provisional result that firms up)."""
    rows = session.execute(text(
        "select m.id, m.a_application_id as a, m.b_application_id as b, m.a_total, m.b_total, true as own "
        "from tournament_match m where m.tournament_id=:t and m.state='done' and m.a_total is not null "
        "union all select m.id, m.a_application_id, m.b_application_id, m.a_total, m.b_total, false "
        "from comparison_match c join tournament_match m on m.id=c.match_id where c.tournament_id=:t "
        "and m.state='done' and m.a_total is not null"), {"t": tid}).all()
    out = [{"id": str(r.id), "a": str(r.a), "b": str(r.b), "a_total": r.a_total, "b_total": r.b_total, "own": r.own}
           for r in rows]
    if live:
        out += [{"id": str(r.id), "a": str(r.a), "b": str(r.b), "a_total": float(r.a_total), "b_total": float(r.b_total),
                 "own": True, "live": True} for r in session.execute(text(
                     "select m.id, m.a_application_id as a, m.b_application_id as b, "
                     "sum(sc.a_score*c.weight)/sum(c.weight) as a_total, sum(sc.b_score*c.weight)/sum(c.weight) as b_total "
                     "from tournament_match m join tournament_score sc on sc.match_id=m.id "
                     "join tournament_category c on c.id=sc.category_id where m.tournament_id=:t and m.state='live' "
                     "group by m.id"), {"t": tid})]
    return out


def playing_now(session, tid) -> set[str]:
    """Who is in a match that is being played right now."""
    return {str(x) for r in session.execute(text(
        "select a_application_id, b_application_id from tournament_match where tournament_id=:t and state='live'"),
        {"t": tid}) for x in r}


# ───────────────────────── the ranking ─────────────────────────
def standings_for(ids: list[str], names: dict[str, str], matches: list[dict], reused: int = 0, playing: set[str] | frozenset = frozenset()) -> dict:
    n = len(ids)
    idx = {a: i for i, a in enumerate(ids)}
    use = [m for m in matches if m["a"] in idx and m["b"] in idx]
    games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in use]
    theta, side, cov = st.fit(n, games)
    s = st.summarize(theta, side, cov)
    wins, losses, played = [0] * n, [0] * n, [0] * n
    for m in use:
        i, j = idx[m["a"]], idx[m["b"]]
        if m.get("live"):
            continue                              # a match in progress moves the ratings but is not a result yet
        played[i] += 1
        played[j] += 1
        if m["a_total"] != m["b_total"]:
            w, lo = (i, j) if m["a_total"] > m["b_total"] else (j, i)
            wins[w] += 1
            losses[lo] += 1
    rows = [{"application_id": ids[i], "name": names[ids[i]], "rank": pos + 1, "rank_lo": int(s.rank_lo[i]),
             "rank_hi": int(s.rank_hi[i]), "rating": round(float(s.rating[i]), 1), "rating_lo": round(float(s.rating_lo[i]), 1),
             "rating_hi": round(float(s.rating_hi[i]), 1), "wins": wins[i], "losses": losses[i], "matches": played[i],
             "playing": ids[i] in playing}
            for pos, i in enumerate(s.order)]
    known = len({frozenset((m["a"], m["b"])) for m in use if not m.get("live")})
    total = n * (n - 1) // 2
    complete = known == total
    left = total - known
    estimate = 0 if (s.resolved or complete) else min(left, st.default_budget(n) if known == 0 else max(len(s.close_calls), 1))
    return {"rows": rows, "known_pairs": known, "total_pairs": total, "reused_matches": reused,
            "resolved": s.resolved, "complete": complete, "confidence": st.CONFIDENCE,
            "side_advantage": round(side, 3), "estimated_new_matches": estimate,
            "close_calls": [{"a": names[ids[i]], "b": names[ids[j]], "p": round(p, 3)} for i, j, p in s.close_calls]}


def standings(session, actor, tid, live: bool = False) -> dict:
    ents = [str(e.application_id) for e in sorted(
        service_for("tournament_entrant", session, actor).list(tournament_id=tid), key=lambda e: e.seed)]
    people = T._names(session, ents)
    ms = matches_of(session, tid, live)
    return standings_for(ents, {a: p["name"] for a, p in people.items()}, ms, sum(1 for m in ms if not m["own"]),
                         playing_now(session, tid))


def preview(session, actor, role_id, app_ids: list[str], criteria: str, categories: list[dict], exchanges: int) -> dict:
    """What a comparison of these candidates already knows, from the cache alone. Runs no model."""
    T._validate(criteria, categories, app_ids)
    ids = list(dict.fromkeys(map(str, app_ids)))
    people = T._people(session, ids)
    cached = cached_matches(session, role_id, T.criteria_hash(criteria, categories, exchanges), people)
    out = standings_for(ids, {a: p["name"] for a, p in people.items()}, list(cached.values()), len(cached))
    out["budget"] = st.default_budget(len(ids))
    return out


def create(session, actor, role_id, name, criteria, categories, app_ids, exchanges=1) -> str:
    """A comparison: a tournament of kind 'compare' whose matches are chosen adaptively. Cached matches among the
    chosen candidates are attached as reused evidence before anything is played."""
    tid = T.create(session, actor, role_id, name, criteria, categories, app_ids, exchanges, kind="compare")
    people = T._people(session, list(dict.fromkeys(map(str, app_ids))))
    for m in cached_matches(session, role_id, T.criteria_hash(criteria, categories, exchanges), people).values():
        service_for("comparison_match", session, actor).create(tournament_id=tid, match_id=m["id"], reused=True)
    return tid


# ───────────────────────── the adaptive run ─────────────────────────
def run(tid: str, actor) -> None:
    """Plays only what the ranking still needs. Each round: fit, stop if settled, else play the most informative
    unplayed pairs side by side, then fit again."""
    cfg = get_settings()
    try:
        with Session(get_engine()) as ses:
            ents = [str(e.application_id) for e in sorted(
                service_for("tournament_entrant", ses, actor).list(tournament_id=tid), key=lambda e: e.seed)]
        n, idx = len(ents), {a: i for i, a in enumerate(ents)}
        budget, spent = st.default_budget(n), 0
        with Session(get_engine()) as ses:       # a restart drops matches that failed (nothing to keep) and continues the numbering
            for tbl in ("tournament_turn", "tournament_score"):
                ses.execute(text(f"delete from {tbl} where match_id in (select id from tournament_match where tournament_id=:t and state='failed')"), {"t": tid})
            ses.execute(text("delete from tournament_match where tournament_id=:t and state='failed'"), {"t": tid})
            ses.commit()
            rnd = ses.execute(text("select coalesce(max(round), 0) from tournament_match where tournament_id=:t"), {"t": tid}).scalar()
            spent = sum(1 for m in matches_of(ses, tid) if m["own"])      # matches this comparison already played count against its budget
        while True:
            with Session(get_engine()) as ses:
                ms = matches_of(ses, tid)
            games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in ms]
            theta, side, cov = st.fit(n, games)
            played = {frozenset((idx[m["a"]], idx[m["b"]])) for m in ms}
            if st.summarize(theta, side, cov).resolved or len(played) == n * (n - 1) // 2 or spent >= budget:
                break
            batch = st.next_pairs(n, played, theta, cov, how_many=min(cfg.tournament_concurrency, budget - spent),
                                  prior_order=list(range(n)))
            a_count = {}
            for m in ms:
                a_count[idx[m["a"]]] = a_count.get(idx[m["a"]], 0) + 1
            rnd += 1
            futures = []
            for slot, (i, j) in enumerate(batch):
                a, b = st.who_is_a(i, j, a_count, {k: k for k in range(n)})
                a_count[a] = a_count.get(a, 0) + 1
                mid = T._match_row(tid, actor, rnd, slot, f"Comparison {spent + slot + 1}", ents[a], ents[b])
                futures.append(T._pool().submit(T._play_match, tid, actor, mid))
            for f in futures:
                f.result()
            spent += len(batch)
            with Session(get_engine()) as ses:      # a failed match stops the comparison; a retry replays it
                if any(m.state == "failed" for m in service_for("tournament_match", ses, actor).list(tournament_id=tid)):
                    raise T.TournamentError("A match did not finish; start the comparison again to retry it.")
        with Session(get_engine()) as ses:
            ms = matches_of(ses, tid)
        games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in ms]
        best = ents[int(np.argmax(st.fit(n, games)[0]))] if ms else None
        T._finish(tid, actor, "done", best)
        bus.publish(tid, {"type": "standings"})
    except Exception:  # noqa: BLE001
        T._finish(tid, actor, "failed", None)



def criteria_library(session, role_id) -> list[dict]:
    """Criteria sets already used in this position (newest first), so a comparison can start from one of them and
    hit the cache of everything already played under it."""
    rows = session.execute(text(
        "select distinct on (v.criteria_hash) v.criteria_hash as h, v.criteria, v.version, v.created_at, t.id as tid, "
        "t.name, t.exchanges from tournament_criteria_version v join tournament t on t.id=v.tournament_id "
        "where t.role_id=:r and v.criteria_hash <> '' order by v.criteria_hash, v.created_at desc"), {"r": role_id}).all()
    out = []
    for r in sorted(rows, key=lambda r: r.created_at, reverse=True):
        cats = session.execute(text("select name, focus, weight from tournament_category where tournament_id=:t and "
                                    "version=:v order by position"), {"t": r.tid, "v": r.version}).all()
        out.append({"hash": r.h, "criteria": r.criteria, "exchanges": r.exchanges, "from": f"{r.name} (v{r.version})",
                    "categories": [{"name": c.name, "focus": c.focus, "weight": c.weight} for c in cats]})
    return out
