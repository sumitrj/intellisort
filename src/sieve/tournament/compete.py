"""Competitions the host designs: who may enter (selection criteria), how many candidates meet in each match group
(match size), how many go through (advance) and how they are judged (match criteria).

The unit stays the duel, which is what the cache, the judges and the true ranking all understand. A match group of
size k plays every duel among its members; the top few go through; groups form again from the survivors until the
survivors fit in one group, whose result decides the competition. Duels already played under the same criteria
(in any earlier tournament or comparison, or in an earlier stage) are reused, never replayed."""
import math
from itertools import combinations

from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.config import get_settings
from sieve.db import get_engine
from sieve.intake.stage import latest_item
from sieve.ranking import ranker
from sieve.ranking import service as ranking
from sieve.services import service_for
from sieve.tournament import compare
from sieve.tournament import service as T
from sieve.tournament import standings as st
from sieve.tournament.bus import bus

MAX_ENTRANTS = 300
TIERS = ("strong", "possible", "unlikely", "unranked")
MINUTES_PER_DUEL = 1          # measured with the local model: one duel is about this long when it has the GPU to itself


# ───────────────────────── selection criteria ─────────────────────────
def clean_selection(spec: dict | None) -> dict:
    """The host's entry rules in a safe, canonical shape. Raises TournamentError for anything unusable."""
    spec = spec or {}
    rules = []
    for r in spec.get("rules") or []:
        op, param, value = r.get("op"), str(r.get("param") or "").strip(), r.get("value")
        if op not in ranker.OP_TEXT or not param:
            raise T.TournamentError("Each selection rule needs a detail and a comparison.")
        if op in (">=", "<="):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise T.TournamentError(f"\"{value}\" must be a number for \"{ranker.OP_TEXT[op]}\".") from None
        elif op.startswith("contains"):
            value = [str(v).strip() for v in (value if isinstance(value, list) else str(value).split(",")) if str(v).strip()]
            if not value:
                raise T.TournamentError("List at least one value to look for.")
        elif value in (None, ""):
            raise T.TournamentError("Give a value to compare with.")
        rules.append({"param": param, "op": op, "value": value})
    top = spec.get("top")
    if top is not None and (not isinstance(top, int) or top < 2):
        raise T.TournamentError("\"Top N\" needs at least 2.")
    return {"tiers": [t for t in spec.get("tiers") or [] if t in TIERS], "rules": rules, "top": top,
            "clear_only": bool(spec.get("clear_only")),
            "include": [str(x) for x in spec.get("include") or []], "exclude": [str(x) for x in spec.get("exclude") or []]}


def _show(v) -> str:
    return ", ".join(map(str, v)) if isinstance(v, list) else (f"{v:g}" if isinstance(v, float) else str(v))


def select(session, actor, role_id, spec: dict | None) -> dict:
    """Who the host's rules let in, in seed order (best ranked first), and why everyone else is out."""
    spec = clean_selection(spec)
    role = service_for("role", session, actor).get(role_id)
    if role is None or not role.current_lens_id:
        raise T.TournamentError("Freeze the hiring criteria and read some CVs first.")
    _, names, key_of = ranking._rules_and_names(session, role.current_lens_id)
    rk = {r["application_id"]: r for r in ranking.ranking(session, actor, role_id)["rows"]}
    chosen, out, clear_total = [], [], 0
    for a in ranking._apps(session, role_id):
        aid, name = str(a.id), a.name or a.filepath
        tier, rank = rk.get(aid, {}).get("tier", "unranked"), rk.get(aid, {}).get("rank")
        det, chk = (latest_item(session, a.id, k, role.current_lens_id) for k in ("details", "check"))
        clear = bool(det and chk and det.state == "done" and chk.state == "done")   # read, double-checked, nothing to review
        clear_total += clear
        row = {"application_id": aid, "name": name, "rank": rank, "tier": tier, "clear": clear}
        if aid in spec["exclude"]:
            out.append({**row, "why": ["removed by the host"]})
            continue
        why: list[str] = []
        if aid not in spec["include"]:
            if spec["clear_only"] and not clear:
                why.append("details are still being read or checked" if not (det and chk)
                           else "some details are flagged for review, so they are not clear")
            if spec["tiers"] and tier not in spec["tiers"]:
                why.append(f"fit is {tier}; only {', '.join(spec['tiers'])} may enter")
            vals = ranking._values(session, actor, a.id, role.current_lens_id, key_of)
            for r in spec["rules"]:
                have = (vals.get(r["param"]) or {}).get("value")
                if ranker.matches(r["op"], have, r["value"]) is not True:
                    found = "not found in the CV" if have in (None, [], "") else f"found {_show(have)}"
                    why.append(f"{names.get(r['param'], r['param'])} {ranker.OP_TEXT[r['op']]} {_show(r['value'])} not met ({found})")
        (out if why else chosen).append({**row, "why": why} if why else {**row, "why": ["added by the host"] if aid in spec["include"] else []})
    chosen.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["name"].casefold()))
    if spec["top"] and len(chosen) > spec["top"]:
        out += [{**r, "why": [f"outside the top {spec['top']}"]} for r in chosen[spec["top"]:]]
        chosen = chosen[:spec["top"]]
    return {"selected": chosen, "excluded": sorted(out, key=lambda r: r["name"].casefold()), "selection": spec,
            "clear_total": clear_total, "pool_total": len(chosen) + len(out)}


# ───────────────────────── the shape of the competition ─────────────────────────
def form_heats(order: list, k: int) -> list[list]:
    """Match groups of at most k from candidates in seed order. Snake-drafted so every group has a spread of
    strengths, and sizes differ by at most one. When everyone fits in one group, that group is the final."""
    n = len(order)
    if n <= k:
        return [list(order)]
    h = math.ceil(n / k)
    heats: list[list] = [[] for _ in range(h)]
    for i, a in enumerate(order):
        rnd, pos = divmod(i, h)
        heats[pos if rnd % 2 == 0 else h - 1 - pos].append(a)
    return heats


def goes_through(size: int, m: int) -> int:
    """How many of a group of `size` advance: m, but never everyone (someone has to lose) and a lone bye passes."""
    return min(m, max(size - 1, 1))


def plan(n: int, k: int, m: int) -> list[dict]:
    """Stage by stage: group sizes, duels to play, how many go through."""
    stages, cur = [], n
    while True:
        heats = [len(h) for h in form_heats(list(range(cur)), k)]
        final = cur <= k
        adv = 1 if final else sum(goes_through(s, m) for s in heats)
        stages.append({"stage": len(stages) + 1, "entering": cur, "heats": heats, "final": final, "advance": adv,
                       "duels": sum(s * (s - 1) // 2 for s in heats)})
        if final:
            return stages
        cur = adv


def _check_format(k: int, m: int) -> None:
    if not 2 <= k <= 6:
        raise T.TournamentError("A match group holds between 2 and 6 candidates.")
    if not 1 <= m <= k - 1:
        raise T.TournamentError(f"Advance between 1 and {k - 1} from each match group of {k}.")


def preview(session, actor, role_id, spec, k: int, m: int, criteria: str = "", categories: list[dict] | None = None,
            exchanges: int = 1) -> dict:
    """Who would compete, the stages that follow, and what is already known. Runs no model."""
    _check_format(k, m)
    sel = select(session, actor, role_id, spec)
    n = len(sel["selected"])
    out = {**sel, "plan": plan(n, k, m) if n >= 2 else [], "cached_duels": 0}
    out["total_duels"] = sum(s["duels"] for s in out["plan"])
    if n >= 2 and criteria.strip() and categories:
        T._validate(criteria, categories, [x["application_id"] for x in sel["selected"]], MAX_ENTRANTS)
        ids = [x["application_id"] for x in sel["selected"]]
        cached = compare.cached_matches(session, role_id, T.criteria_hash(criteria, categories, exchanges), T._people(session, ids))
        first = form_heats(ids, k)
        out["cached_duels"] = sum(1 for heat in first for a, b in combinations(heat, 2) if frozenset((a, b)) in cached)
    first_stage = out["plan"][0]["duels"] if out["plan"] else 0
    out["minutes"] = max(0, round((first_stage - out["cached_duels"]) * MINUTES_PER_DUEL / get_settings().tournament_concurrency))
    return out


def create(session, actor, role_id, name, spec, k: int, m: int, criteria: str, categories: list[dict], exchanges: int = 1) -> str:
    _check_format(k, m)
    sel = select(session, actor, role_id, spec)
    ids = [x["application_id"] for x in sel["selected"]]
    if len(ids) < 2:
        raise T.TournamentError("The selection lets fewer than 2 candidates in. Loosen the entry rules.")
    if len(ids) > MAX_ENTRANTS:
        raise T.TournamentError(f"At most {MAX_ENTRANTS} candidates can compete. Narrow the selection (try Top {MAX_ENTRANTS}).")
    return T.create(session, actor, role_id, name or None, criteria, categories, ids, exchanges, kind="competition",
                    selection=sel["selection"], match_size=k, advance=m, limit=MAX_ENTRANTS)


# ───────────────────────── playing it ─────────────────────────
def _link_reused(session, actor, tid, match_id: str) -> None:
    svc = service_for("comparison_match", session, actor)
    if svc.get((tid, match_id)) is None:
        svc.create(tournament_id=tid, match_id=match_id, reused=True)


def run(tid: str, actor) -> None:
    try:
        with Session(get_engine()) as ses:
            t = service_for("tournament", ses, actor).get(tid)
            k, m, role_id = t.match_size, t.advance, t.role_id
            ents = sorted(service_for("tournament_entrant", ses, actor).list(tournament_id=tid), key=lambda e: e.seed)
            ids, seed = [str(e.application_id) for e in ents], {str(e.application_id): e.seed for e in ents}
            chash = service_for("tournament_criteria_version", ses, actor).list(tournament_id=tid, version=t.criteria_version)[0].criteria_hash
            people = T._people(ses, ids)
        names = {a: p["name"] for a, p in people.items()}
        order, stage, champion = list(ids), 0, None
        while True:
            stage += 1
            heats = form_heats(order, k)
            final = len(order) <= k
            with Session(get_engine()) as ses:
                known = {frozenset((x["a"], x["b"])) for x in compare.matches_of(ses, tid)}
                a_count: dict[str, int] = {}
                for x in compare.matches_of(ses, tid):
                    a_count[x["a"]] = a_count.get(x["a"], 0) + 1
                cache = compare.cached_matches(ses, role_id, chash, people)
                todo = []
                for hi, heat in enumerate(heats, 1):
                    for pi, (a_id, b_id) in enumerate(combinations(heat, 2)):    # the pair's place in its group is its identity
                        pair = frozenset((a_id, b_id))
                        if pair in known:
                            continue
                        if pair in cache:                      # played before under these criteria: reuse, do not replay
                            _link_reused(ses, actor, tid, cache[pair]["id"])
                            known.add(pair)
                            continue
                        todo.append((hi, pi, a_id, b_id))
                ses.commit()
            futures = []
            for hi, pi, a_id, b_id in todo:
                a, b = st.who_is_a(a_id, b_id, a_count, seed)
                a_count[a] = a_count.get(a, 0) + 1
                mid = T._match_row(tid, actor, stage, hi * 100 + pi, f"Stage {stage} · Heat {hi}", a, b, heat=hi)
                futures.append(T._pool().submit(T._play_match, tid, actor, mid))
            for f in futures:
                f.result()
            with Session(get_engine()) as ses:
                if any(x.state == "failed" for x in service_for("tournament_match", ses, actor).list(tournament_id=tid)):
                    raise T.TournamentError("A match did not finish; start the competition again to retry it.")
                ms = compare.matches_of(ses, tid)
                ses.execute(text("delete from competition_heat where tournament_id=:t and stage=:s"), {"t": tid, "s": stage})
                advancing: list[str] = []
                for hi, heat in enumerate(heats, 1):
                    rows = compare.standings_for(heat, names, ms)["rows"]
                    through = 1 if final else goes_through(len(heat), m)
                    for r in rows:
                        service_for("competition_heat", ses, actor).create(
                            tournament_id=tid, stage=stage, heat=hi, application_id=r["application_id"], heat_rank=r["rank"],
                            rating=r["rating"], advanced=r["rank"] <= through)
                    advancing += [r["application_id"] for r in rows[:through]]
                    if final:
                        champion = rows[0]["application_id"]
                ses.commit()
            bus.publish(tid, {"type": "standings"})
            bus.publish(tid, {"type": "stage", "stage": stage})
            if final:
                break
            order = sorted(advancing, key=lambda a: seed[a])
        T._finish(tid, actor, "done", champion)
    except Exception:  # noqa: BLE001
        T._finish(tid, actor, "failed", None)


def heats_of(session, tid) -> list[dict]:
    rows = session.execute(text(
        "select h.stage, h.heat, h.application_id, h.heat_rank, h.rating, h.advanced, coalesce(cv.name, dv.filepath) as name "
        "from competition_heat h join application a on a.id=h.application_id join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
        "where h.tournament_id=:t order by h.stage, h.heat, h.heat_rank"), {"t": tid}).all()
    out: dict[tuple, dict] = {}
    for r in rows:
        g = out.setdefault((r.stage, r.heat), {"stage": r.stage, "heat": r.heat, "rows": []})
        g["rows"].append({"application_id": str(r.application_id), "name": r.name, "heat_rank": r.heat_rank,
                          "rating": round(float(r.rating)), "advanced": r.advanced})
    return list(out.values())
