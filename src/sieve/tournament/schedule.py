"""The scheduling step: which comparisons must happen so that the candidates end up in a SORTED list.

Why neighbours. A list is proven sorted (given a consistent comparator) when every pair of neighbouring candidates has a duel
won in the right direction: that is the certificate, and it needs only n-1 duels. So the schedule is built from neighbours in the
best current order:
  * order the candidates by what is already known (rating from cached duels, else the rule-based fit ranking);
  * Round 1 pairs positions (1,2) (3,4) (5,6)...; Round 2 pairs (2,3) (4,5)...: nobody plays twice in a round, so a round runs side by side;
  * pairs already played are skipped (their result is reused for free);
  * after the round(s), refit the ratings: if results moved someone, the order changed, the neighbours changed, and the next pass
    schedules only the new neighbour pairs. It stops when every neighbouring pair is settled, or the budget is spent.
A goal of 'top N' certifies only the first N places and the boundary below them, so it costs about N duels instead of n-1.
Compared with sorting from scratch (merge sort: about n*log2 n duels, mostly sequential), seeding from what is known is far cheaper."""
import math

import numpy as np
from sqlalchemy.orm import Session

from sieve.config import get_settings
from sieve.db import get_engine
from sieve.services import service_for
from sieve.tournament import compare, compete
from sieve.tournament import service as T
from sieve.tournament import standings as st
from sieve.tournament.bus import bus

GOALS = ("full", "top")
MAX_PASSES = 6
CORRECTION_SHARE = 0.3       # a rule of thumb for the preview: later passes fix about this share of the first pass


def adjacent_rounds(order: list, played: set[frozenset], goal: str = "full", top: int | None = None) -> list[list[tuple]]:
    """Rounds of neighbour pairs for this order, best first. Pure: only positions and what is already played matter."""
    limit = len(order) if goal == "full" or not top else min(len(order), top + 1)     # top N: the N places and the one just below
    rounds = []
    for start in (0, 1):
        pairs = [(order[i], order[i + 1]) for i in range(start, limit - 1, 2) if frozenset((order[i], order[i + 1])) not in played]
        if pairs:
            rounds.append(pairs)
    return rounds


def refine(order: list, winners: dict[frozenset, object]) -> list:
    """Make the order agree with every direct result between neighbours: if the lower-placed of two neighbours beat the higher-placed one,
    swap them, and repeat (a bubble pass over known results only). The fitted ratings propose the order; a direct duel outranks them."""
    order = list(order)
    for _ in range(len(order) * len(order) or 1):
        moved = False
        for i in range(len(order) - 1):
            if winners.get(frozenset((order[i], order[i + 1]))) == order[i + 1]:
                order[i], order[i + 1] = order[i + 1], order[i]
                moved = True
        if not moved:
            break
    return order


def certificate(order: list, winners: dict[frozenset, object], goal: str = "full", top: int | None = None) -> dict:
    """How much of the order is proven. `winners` maps a played pair to who won. A neighbouring pair is 'confirmed' when the higher-placed
    candidate won, 'disputed' when the lower one did, 'open' when they never met."""
    limit = len(order) if goal == "full" or not top else min(len(order), top + 1)
    confirmed = disputed = open_ = 0
    bad = []
    for i in range(limit - 1):
        w = winners.get(frozenset((order[i], order[i + 1])))
        if w is None:
            open_ += 1
        elif w == order[i]:
            confirmed += 1
        else:
            disputed += 1
            bad.append((order[i], order[i + 1]))
    return {"neighbour_pairs": max(limit - 1, 0), "confirmed": confirmed, "disputed": disputed, "open": open_, "sorted_proven": open_ == 0 and disputed == 0, "disputed_pairs": bad}


def _order(ids: list[str], games: list, idx: dict[str, int]):
    """Best-first indices: by the fitted rating when there is evidence, else the given (rule-based fit) order."""
    n = len(ids)
    if not games:
        return list(range(n)), np.zeros(n), np.eye(n + 1)
    theta, _side, cov = st.fit(n, games)
    return [int(i) for i in np.argsort(-theta, kind="stable")], theta, cov


def preview(session, actor, role_id, spec, criteria: str, categories: list[dict], exchanges: int = 1, goal: str = "full", top: int | None = None) -> dict:
    """The first pass of the schedule, concretely, and what the whole job should cost. Runs no model."""
    if goal not in GOALS:
        raise T.TournamentError("Goal must be 'full' (everyone sorted) or 'top' (the top N sorted).")
    sel = compete.select(session, actor, role_id, spec)
    people = sel["selected"]
    ids = [p["application_id"] for p in people]
    n = len(ids)
    if n < 2:
        raise T.TournamentError("Fewer than 2 candidates are selected.")
    if goal == "top" and (not top or top < 2):
        raise T.TournamentError("Say how many places to sort (at least 2).")
    names = {p["application_id"]: p["name"] for p in people}
    cached: dict = {}
    if criteria.strip() and categories:
        T._validate(criteria, categories, ids, compete.MAX_ENTRANTS)
        cached = compare.cached_matches(session, role_id, T.criteria_hash(criteria, categories, exchanges), T._people(session, ids))
    idx = {a: i for i, a in enumerate(ids)}
    games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in cached.values()]
    order, theta, _ = _order(ids, games, idx)
    played = {frozenset((idx[m["a"]], idx[m["b"]])) for m in cached.values()}
    winners = {frozenset((idx[m["a"]], idx[m["b"]])): (idx[m["a"]] if m["a_total"] > m["b_total"] else idx[m["b"]]) for m in cached.values() if m["a_total"] != m["b_total"]}
    order = refine(order, winners)
    rounds = adjacent_rounds(order, played, goal, top)
    rank = {i: r for r, i in enumerate(order, 1)}
    out_rounds = []
    for r, pairs in enumerate(rounds, 1):
        out_rounds.append({"round": r, "label": "positions 1-2, 3-4, 5-6..." if pairs and rank[pairs[0][0]] % 2 == 1 else "positions 2-3, 4-5, 6-7...", "duels": len(pairs), "pairs": [
            {"a": names[ids[i]], "b": names[ids[j]], "a_id": ids[i], "b_id": ids[j], "positions": [rank[i], rank[j]],
             "why": f"neighbours in the current order (places {rank[i]} and {rank[j]}); "
                    + (f"ratings differ by {round(abs(theta[i] - theta[j]) * 173.7)} points" if games else "no results yet, ordered by the rule-based fit ranking")}
            for i, j in pairs]})
    new = sum(len(p) for p in rounds)
    cert = certificate(order, winners, goal, top)
    need = cert["neighbour_pairs"]
    extra = math.ceil(CORRECTION_SHARE * need) if need else 0
    conc = max(1, get_settings().tournament_concurrency)
    return {"goal": goal, "top": top, "entrants": n, "selection": sel["selection"], "known_duels": len(cached), "neighbour_pairs_to_prove": need,
            "already_confirmed": cert["confirmed"], "disputed": cert["disputed"], "first_pass_duels": new, "expected_extra_duels": extra,
            "expected_total_duels": new + extra, "rounds": out_rounds, "minutes": max(0, round((new + extra) * compete.MINUTES_PER_DUEL / conc)),
            "comparison": {"this_schedule_duels": new + extra, "knockout_duels_for_the_winner_only": n - 1, "merge_sort_duels_from_scratch": math.ceil(n * math.log2(max(n, 2)) - 1.25 * n)},
            "stops_when": "every neighbouring pair in the final order has a duel won by the higher-placed candidate (the list is then proven sorted), or the budget is spent"}


def create(session, actor, role_id, name, spec, criteria: str, categories: list[dict], exchanges: int = 1, goal: str = "full", top: int | None = None) -> str:
    sel = compete.select(session, actor, role_id, spec)
    ids = [x["application_id"] for x in sel["selected"]]
    if len(ids) < 2:
        raise T.TournamentError("The selection lets fewer than 2 candidates in. Loosen the entry rules.")
    if len(ids) > compete.MAX_ENTRANTS:
        raise T.TournamentError(f"At most {compete.MAX_ENTRANTS} candidates can be scheduled. Narrow the selection.")
    if goal not in GOALS or (goal == "top" and (not top or top < 2)):
        raise T.TournamentError("Choose goal 'full', or 'top' with at least 2 places.")
    tid = T.create(session, actor, role_id, name or None, criteria, categories, ids, exchanges, kind="compare", limit=compete.MAX_ENTRANTS,
                   selection={**sel["selection"], "schedule": {"goal": goal, "top": top}})
    for m in compare.cached_matches(session, role_id, T.criteria_hash(criteria, categories, exchanges), T._people(session, ids)).values():
        service_for("comparison_match", session, actor).create(tournament_id=tid, match_id=m["id"], reused=True)
    return tid


def _retry_failed(tid: str, actor, tries: int = 2) -> None:
    """A duel whose judges skipped a category is played again, up to `tries` times, before the schedule gives up on it."""
    for _ in range(tries):
        with Session(get_engine()) as ses:
            bad = [str(m.id) for m in service_for("tournament_match", ses, actor).list(tournament_id=tid) if m.state == "failed"]
        if not bad:
            return
        futures = [T._pool().submit(T._play_match, tid, actor, mid) for mid in bad]
        for f in futures:
            f.result()


def run(tid: str, actor) -> None:
    """Plays the schedule pass by pass until the order is proven, re-planning from the results after every pass."""
    try:
        with Session(get_engine()) as ses:
            t = service_for("tournament", ses, actor).get(tid)
            ents = [str(e.application_id) for e in sorted(service_for("tournament_entrant", ses, actor).list(tournament_id=tid), key=lambda e: e.seed)]
            plan_spec = (t.selection or {}).get("schedule") or {}
            rnd = ses.execute(compare.text("select coalesce(max(round), 0) from tournament_match where tournament_id=:t"), {"t": tid}).scalar()
        _retry_failed(tid, actor)
        goal, top = plan_spec.get("goal", "full"), plan_spec.get("top")
        n = len(ents)
        idx = {a: i for i, a in enumerate(ents)}
        budget = max(3 * n, 12)
        spent = 0
        for p in range(1, MAX_PASSES + 1):
            with Session(get_engine()) as ses:
                ms = compare.matches_of(ses, tid)
            games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in ms]
            order, _, _ = _order(ents, games, idx)
            played = {frozenset((idx[m["a"]], idx[m["b"]])) for m in ms}
            order = refine(order, {frozenset((idx[m["a"]], idx[m["b"]])): (idx[m["a"]] if m["a_total"] > m["b_total"] else idx[m["b"]]) for m in ms if m["a_total"] != m["b_total"]})
            rounds = adjacent_rounds(order, played, goal, top)
            if not rounds or spent >= budget:
                break
            a_count: dict[int, int] = {}
            for m in ms:
                a_count[idx[m["a"]]] = a_count.get(idx[m["a"]], 0) + 1
            for r, pairs in enumerate(rounds, 1):
                futures = []
                for slot, (i, j) in enumerate(pairs[:max(0, budget - spent)]):
                    a, b = st.who_is_a(i, j, a_count, {k: k for k in range(n)})
                    a_count[a] = a_count.get(a, 0) + 1
                    rnd += 1
                    mid = T._match_row(tid, actor, rnd, slot, f"Pass {p} · Round {r}", ents[a], ents[b])
                    futures.append(T._pool().submit(T._play_match, tid, actor, mid))
                for f in futures:
                    f.result()
                _retry_failed(tid, actor)
                spent += len(futures)
                with Session(get_engine()) as ses:      # a failed match stops the schedule; starting it again replays only that match
                    if any(m.state == "failed" for m in service_for("tournament_match", ses, actor).list(tournament_id=tid)):
                        raise T.TournamentError("A match did not finish; start the schedule again to retry it.")
                bus.publish(tid, {"type": "standings"})
        with Session(get_engine()) as ses:
            ms = compare.matches_of(ses, tid)
        games = [st.Game(idx[m["a"]], idx[m["b"]], st.outcome(m["a_total"], m["b_total"])) for m in ms]
        fin = refine(_order(ents, games, idx)[0], {frozenset((idx[m["a"]], idx[m["b"]])): (idx[m["a"]] if m["a_total"] > m["b_total"] else idx[m["b"]]) for m in ms if m["a_total"] != m["b_total"]})
        best = ents[fin[0]] if ms else None
        T._finish(tid, actor, "done", best)
        bus.publish(tid, {"type": "standings"})
    except Exception:  # noqa: BLE001
        T._finish(tid, actor, "failed", None)
