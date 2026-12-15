"""Results of a tournament as a graded leaderboard, a duel-by-duel comparison and a head-to-head explanation, plus
Excel/CSV files of the same. Everything is read from what was already played; no model is called.

Place: for a competition, the champion first, then by the stage reached (later is better), then wins, then average
score margin. For any other kind, by the fitted rating. Grade: A+ champion, A last four, B/C/D/E by how far they got."""
import csv
import io
import math
import re
import time
from collections import defaultdict

from sqlalchemy import text

from sieve.services import service_for
from sieve.tournament import compare, engine
from sieve.tournament import service as T

GRADES = [("A+", "Champion"), ("A", "Reached stage 8 or later (last four)"), ("B", "Lost in stage 6 or 7"),
          ("C", "Lost in stage 4 or 5"), ("D", "Lost in stage 2 or 3"), ("E", "Lost in stage 1")]


def _stage(label: str | None) -> int | None:
    m = re.search(r"Stage (\d+)", label or "")
    return int(m.group(1)) if m else None


def _grade(out_stage: int | None, champion: bool, place: int, n: int, competition: bool) -> str:
    if champion:
        return "A+"
    if competition and out_stage:
        return "A" if out_stage >= 8 else "B" if out_stage >= 6 else "C" if out_stage >= 4 else "D" if out_stage >= 2 else "E"
    q = place / max(n, 1)                      # not a knockout: grade by position in the ranking
    return "A" if q <= .05 else "B" if q <= .15 else "C" if q <= .4 else "D" if q <= .75 else "E"


def duels(session, tid) -> list[dict]:
    """Every finished duel the tournament stands on: its own and those borrowed from earlier runs."""
    rows = session.execute(text(
        "select m.id, m.label, m.a_application_id as a, m.b_application_id as b, m.winner_application_id as w, m.a_total, m.b_total, "
        "m.summary, m.finished_at, true as own from tournament_match m where m.tournament_id=:t and m.state='done' and m.a_total is not null "
        "union all select m.id, m.label, m.a_application_id, m.b_application_id, m.winner_application_id, m.a_total, m.b_total, "
        "m.summary, m.finished_at, false from comparison_match c join tournament_match m on m.id=c.match_id "
        "where c.tournament_id=:t and m.state='done' and m.a_total is not null"), {"t": str(tid)}).all()
    seen, out = set(), []
    for r in rows:
        if str(r.id) in seen:
            continue
        seen.add(str(r.id))
        out.append({"id": str(r.id), "label": r.label, "stage": _stage(r.label), "a": str(r.a), "b": str(r.b),
                    "winner": str(r.w) if r.w else None, "a_total": float(r.a_total), "b_total": float(r.b_total),
                    "summary": r.summary, "finished_at": r.finished_at, "own": bool(r.own)})
    return sorted(out, key=lambda d: (d["stage"] or 0, d["label"] or "", str(d["finished_at"])))


def _scores(session, ids: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    if not ids:
        return out
    for r in session.execute(text(
            "select s.match_id, c.name, c.weight, c.position, s.a_score, s.b_score from tournament_score s "
            "join tournament_category c on c.id=s.category_id where s.match_id = any(cast(:ids as uuid[])) order by c.position"),
            {"ids": ids}):
        out[str(r.match_id)].append({"category": r.name, "weight": float(r.weight), "a": float(r.a_score), "b": float(r.b_score)})
    return out


_memo: dict = {}


def _fresh(key, ttl, make):
    """A result that is expensive to fit and read by several screens at once: kept for a few seconds. A finished
    tournament does not change, and a running one is refreshed every `ttl` seconds."""
    hit = _memo.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    val = make()
    _memo[key] = (time.monotonic(), val)
    if len(_memo) > 64:
        _memo.pop(next(iter(_memo)))
    return val


def leaderboard(session, actor, tid) -> dict:
    return _fresh(("lb", str(tid)), 20, lambda: _leaderboard(session, actor, tid))


def _leaderboard(session, actor, tid) -> dict:
    t = T.snapshot_header(session, actor, tid)
    comp = t["kind"] == "competition"
    st = compare.standings(session, actor, tid)
    rated = {r["application_id"]: r for r in st["rows"]}
    ds = duels(session, tid)
    P = defaultdict(lambda: {"w": 0, "l": 0, "pf": 0.0, "pa": 0.0, "out": None})
    for d in ds:
        if not d["winner"]:
            continue
        w = d["winner"]
        lo = d["a"] if w == d["b"] else d["b"]
        wt, lt = (d["a_total"], d["b_total"]) if w == d["a"] else (d["b_total"], d["a_total"])
        P[w]["w"] += 1
        P[lo]["l"] += 1
        P[w]["pf"] += wt
        P[w]["pa"] += lt
        P[lo]["pf"] += lt
        P[lo]["pa"] += wt
        if d["stage"]:
            P[lo]["out"] = max(P[lo]["out"] or 0, d["stage"])
    # performance is several things at once: each candidate's average score in every category, over all their duels
    sc = _scores(session, [d["id"] for d in ds])
    sums: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for d in ds:
        for c in sc.get(d["id"], []):
            sums[d["a"]][c["category"]].append(c["a"])
            sums[d["b"]][c["category"]].append(c["b"])
    cat_meta: dict[str, float] = {}
    for d in ds:
        for c in sc.get(d["id"], []):
            cat_meta.setdefault(c["category"], c["weight"])
    champ = t["winner"]
    ents = t["entrants"]
    if comp:
        order = sorted(ents, key=lambda e: (0 if e["application_id"] == champ else 1, -(P[e["application_id"]]["out"] or 0),
                                            -P[e["application_id"]]["w"], -(P[e["application_id"]]["pf"] - P[e["application_id"]]["pa"])))
    else:
        order = sorted(ents, key=lambda e: rated.get(e["application_id"], {}).get("rank", 10**6))
    rows = []
    for place, e in enumerate(order, 1):
        i = e["application_id"]
        p, n = P[i], P[i]["w"] + P[i]["l"]
        r = rated.get(i, {})
        champion = i == champ
        rows.append({"place": place, "application_id": i, "name": e["name"], "grade": _grade(p["out"], champion, place, len(ents), comp),
                     "result": "Champion" if champion else (f"Out in stage {p['out']}" if p["out"] else "Ranked" if not comp else "Still in"),
                     "profile": {k: round(sum(v) / len(v), 2) for k, v in sums.get(i, {}).items()}, "exit_stage": p["out"], "wins": p["w"], "losses": p["l"], "duels": n, "win_rate": round(p["w"] / n, 3) if n else None,
                     "avg_for": round(p["pf"] / n, 2) if n else None, "avg_against": round(p["pa"] / n, 2) if n else None,
                     "rating": r.get("rating"), "rating_lo": r.get("rating_lo"), "rating_hi": r.get("rating_hi"),
                     "seed": e["seed"], "prior_rank": e.get("rank"), "tier": e.get("tier")})
    winners = {frozenset((d["a"], d["b"])): d["winner"] for d in ds if d["winner"]}
    from sieve.tournament import (
        schedule,  # imported here: schedule imports this package's other modules
    )
    if t.get("scheduled"):                     # a scheduled run's places follow its direct neighbour results, not the rating alone
        fixed = schedule.refine([r["application_id"] for r in rows], winners)
        by_id = {r["application_id"]: r for r in rows}
        rows = [{**by_id[i], "place": k} for k, i in enumerate(fixed, 1)]
    proof = schedule.certificate([r["application_id"] for r in rows], winners) if not comp else None
    return {"tournament": t, "certificate": proof, "rows": rows, "duel_count": len(ds), "categories": [{"name": k, "weight": w} for k, w in cat_meta.items()], "met": [[d["a"], d["b"]] for d in ds], "grades": [{"grade": g, "meaning": m} for g, m in GRADES]}


def duel_table(session, tid, names: dict[str, str]) -> list[dict]:
    ds = duels(session, tid)
    sc = _scores(session, [d["id"] for d in ds])
    out = []
    for d in ds:
        out.append({**d, "a_name": names.get(d["a"], "?"), "b_name": names.get(d["b"], "?"),
                    "winner_name": names.get(d["winner"], ""), "margin": round(abs(d["a_total"] - d["b_total"]), 2),
                    "categories": sc.get(d["id"], [])})
    return out


# ───────────────────────── head to head: why A is ahead of B ─────────────────────────
def _detail(session, d: dict, a: str) -> dict:
    """One duel explained from the point of view of candidate `a` (the one the question is about)."""
    flip = d["a"] != a
    cats = _scores(session, [d["id"]]).get(d["id"], [])
    cats = [{"category": c["category"], "weight": c["weight"], "a": c["b"] if flip else c["a"], "b": c["a"] if flip else c["b"]} for c in cats]
    ta, tb = (d["b_total"], d["a_total"]) if flip else (d["a_total"], d["b_total"])
    turns = [{"seq": r.seq, "speaker": r.speaker, "category": r.category, "text": r.text, "quotes_total": r.quotes_total,
              "quotes_verified": r.quotes_verified} for r in session.execute(text(
                  "select t.seq, t.speaker, c.name as category, t.text, t.quotes_total, t.quotes_verified from tournament_turn t "
                  "left join tournament_category c on c.id=t.category_id where t.match_id=:m order by t.seq"), {"m": d["id"]})]
    if flip:     # judge lines were written in the match's own A/B terms: say which is which
        turns = [{**x, "text": re.sub(r"\bCandidate ([AB])\b", lambda m: "Candidate " + ("B" if m.group(1) == "A" else "A"), x["text"])} for x in turns]
    swing = max(cats, key=lambda c: abs(c["a"] - c["b"]) * c["weight"], default=None)
    return {"match_id": d["id"], "label": d["label"], "a_total": ta, "b_total": tb, "margin": round(abs(ta - tb), 2),
            "winner": a if (d["winner"] == a) else (d["winner"] if d["winner"] else None), "categories": cats,
            "biggest_swing": swing["category"] if swing else None, "summary": d["summary"], "turns": turns,
            "a_won_categories": sum(c["a"] > c["b"] for c in cats), "b_won_categories": sum(c["b"] > c["a"] for c in cats)}


def _context(session, actor, tid) -> dict:
    """What the tournament judged on, so the same judgement can be asked again for any pair."""
    t = service_for("tournament", session, actor).get(tid)
    cats = [{"name": c.name, "focus": c.focus, "weight": c.weight} for c in sorted(
        service_for("tournament_category", session, actor).list(tournament_id=tid, version=t.criteria_version), key=lambda c: c.position)]
    return {"role_id": str(t.role_id), "criteria": t.criteria, "categories": cats, "exchanges": t.exchanges,
            "hash": T.criteria_hash(t.criteria, cats, t.exchanges)}


def _duel_row(session, mid: str) -> dict:
    r = session.execute(text(
        "select id, label, a_application_id as a, b_application_id as b, winner_application_id as w, a_total, b_total, summary, finished_at "
        "from tournament_match where id=:m"), {"m": mid}).one()
    return {"id": str(r.id), "label": r.label, "stage": _stage(r.label), "a": str(r.a), "b": str(r.b), "winner": str(r.w) if r.w else None,
            "a_total": float(r.a_total), "b_total": float(r.b_total), "summary": r.summary, "finished_at": r.finished_at, "own": False}


def _first_person(txt: str, was_a: bool) -> str:
    """A judge line is written about 'Candidate A' and 'Candidate B' (or 'A:' / 'B:') of its own match: say 'this
    candidate' and 'their opponent' instead, so the line makes sense next to the pair being compared."""
    me, other = ("A", "B") if was_a else ("B", "A")
    for who, label in ((me, "this candidate"), (other, "their opponent")):
        txt = re.sub(rf"\bCandidate {who}\b", label, txt)
        txt = re.sub(rf"\b{who}(?=['\u2019]s\b)", label, txt)
        txt = re.sub(rf"(?<![A-Za-z]){who}(?=:)", label, txt)
    return re.sub(r"\s*[-\u2013]\s*OK\s*$", "", txt).strip()


def _profile(session, ds: list[dict], who: str) -> dict:
    """How one candidate fared, category by category, over every duel they played."""
    mine = [d for d in ds if who in (d["a"], d["b"])]
    sc = _scores(session, [d["id"] for d in mine])
    tot: dict[str, list[float]] = defaultdict(list)
    best: dict[str, tuple[float, dict, bool]] = {}
    for d in mine:
        was_a = d["a"] == who
        for c in sc.get(d["id"], []):
            v = c["a"] if was_a else c["b"]
            tot[c["category"]].append(v)
            if c["category"] not in best or v > best[c["category"]][0]:
                best[c["category"]] = (v, d, was_a)
    return {"duels": len(mine), "avg": {k: round(sum(v) / len(v), 2) for k, v in tot.items()}, "best": best}


def _line(session, d: dict, category: str, was_a: bool) -> str | None:
    for r in session.execute(text(
            "select t.text from tournament_turn t join tournament_category c on c.id=t.category_id where t.match_id=:m and c.name=:c "
            "and t.speaker='judge' order by t.seq"), {"m": d["id"], "c": category}):
        line = re.sub(r"^\[?JUDGE \d+\]?:?\s*", "", r.text).strip()
        if "\n" in line or len(line) > 420 or not re.search(r"\bA\s*=\s*\d", line):      # older matches were written as a long script: skip those
            continue
        line = re.sub(r"[;,.]?\s*\b[AB]\s*=\s*\d+(\.\d+)?", "", line).strip(" ;,.")
        return _first_person(line, was_a)
    return None


def headtohead(session, actor, tid, a: str, b: str) -> dict:
    """Why A is ahead of B, in the strongest evidence available:
      1. 'direct'  - they met (in this tournament, or in any earlier one judged the same way): the duel, explained;
      2. 'profile' - they never met: each one's record category by category, the judges' own words from their best
                     duels, and the rating model's odds. This is an estimate and says so; the app can settle it by
                     playing the duel now (kind 'profile' carries can_play);
      3. 'model'   - one of them has no duels at all: the rating estimate only."""
    ds = duels(session, tid)
    names = {e["application_id"]: e["name"] for e in T.snapshot_header(session, actor, tid)["entrants"]}
    if a not in names or b not in names:
        raise T.TournamentError("Both candidates must be entrants of this tournament.")
    direct = [d for d in ds if {d["a"], d["b"]} == {a, b}]
    ctx = _context(session, actor, tid)
    if not direct:       # played in another tournament with the same judges and the same CVs?
        hit = compare.cached_matches(session, ctx["role_id"], ctx["hash"], T._people(session, [a, b])).get(frozenset((a, b)))
        if hit:
            direct = [_duel_row(session, hit["id"])]
    st = {r["application_id"]: r for r in compare.standings(session, actor, tid)["rows"]}
    gap = (st[a]["rating"] - st[b]["rating"]) if a in st and b in st else 0.0
    prob = round(1 / (1 + math.exp(-gap / 173.7)), 3)
    out = {"a": {"id": a, "name": names[a]}, "b": {"id": b, "name": names[b]}, "can_play": True,
           "model": {"rating_gap": round(gap, 1), "p_a_beats_b": prob, "a_rating": st.get(a, {}).get("rating"), "b_rating": st.get(b, {}).get("rating")}}
    if direct:
        d = [_detail(session, x, a) for x in direct]
        lead = d[0]
        return {**out, "kind": "direct", "can_play": False, "duels": d,
                "verdict": f"{names[a] if lead['a_total'] > lead['b_total'] else names[b]} won the duel, {max(lead['a_total'], lead['b_total'])} to "
                           f"{min(lead['a_total'], lead['b_total'])}."}
    pa, pb = _profile(session, ds, a), _profile(session, ds, b)
    cats = [{"category": k, "a": pa["avg"].get(k), "b": pb["avg"].get(k), "weight": next((c["weight"] for c in ctx["categories"] if c["name"] == k), 1.0)}
            for k in sorted(set(pa["avg"]) | set(pb["avg"]))]
    both = [c for c in cats if c["a"] is not None and c["b"] is not None]
    if not both:
        return {**out, "kind": "model", "profile": {"a_duels": pa["duels"], "b_duels": pb["duels"], "categories": []},
                "verdict": f"They never met and at least one has no duels on record. Rating estimate only: {names[a]} has a {round(prob * 100)}% chance."}
    lead_a = sum(c["a"] > c["b"] for c in both)
    swing = max(both, key=lambda c: abs(c["a"] - c["b"]) * c["weight"])
    ahead = a if (sum((c["a"] - c["b"]) * c["weight"] for c in both)) >= 0 else b
    evidence = []
    for who, prof in ((a, pa), (b, pb)):
        for cat in sorted(both, key=lambda c: -abs(c["a"] - c["b"]) * c["weight"])[:2]:
            hit = prof["best"].get(cat["category"])
            if hit:
                line = _line(session, hit[1], cat["category"], hit[2])
                if line:
                    evidence.append({"who": who, "name": names[who], "category": cat["category"], "score": hit[0], "match": hit[1]["label"], "text": line})
    verdict = (f"They never met, so this is an estimate, not a result. Over their own duels ({pa['duels']} vs {pb['duels']}), "
               f"{names[a]} scores higher in {lead_a} of {len(both)} categories; the biggest gap is {swing['category']} "
               f"({swing['a']} vs {swing['b']}). The rating model puts {names[ahead]} ahead and gives {names[a]} a {round(prob * 100)}% chance in a duel.")
    return {**out, "kind": "profile", "ahead": ahead, "verdict": verdict, "profile": {"a_duels": pa["duels"], "b_duels": pb["duels"], "categories": cats},
            "evidence": evidence}


def play_duel(session, actor, tid, a: str, b: str) -> str:
    """Settles a pair that never met: a real duel between them under the tournament's own criteria, judged the same way."""
    ctx = _context(session, actor, tid)
    names = {e["application_id"]: e["name"] for e in T.snapshot_header(session, actor, tid)["entrants"]}
    return compare.create(session, actor, ctx["role_id"], f"Head to head: {names[a]} vs {names[b]}", ctx["criteria"], ctx["categories"], [a, b], ctx["exchanges"])


def sanity(session, actor, tid) -> list[dict]:
    return _fresh(("sanity", str(tid)), 60, lambda: _sanity(session, actor, tid))


def _sanity(session, actor, tid) -> list[dict]:
    """Checks that the tournament's records agree with each other. Each check says what it looked at."""
    lb = leaderboard(session, actor, tid)
    t, rows = lb["tournament"], lb["rows"]
    ds = duels(session, tid)
    sc = _scores(session, [d["id"] for d in ds])
    comp = t["kind"] == "competition"
    out: list[dict] = []

    def check(name, ok, detail):
        out.append({"check": name, "ok": bool(ok), "detail": detail})

    n = len(rows)
    check("Everyone is placed", n == len(t["entrants"]) and sorted(r["place"] for r in rows) == list(range(1, n + 1)), f"{n} entrants, places 1 to {n}")
    losses = defaultdict(int)
    for d in ds:
        if d["winner"]:
            losses[d["a"] if d["winner"] == d["b"] else d["b"]] += 1
    if comp and t["status"] == "done":
        check("A knockout needs one duel fewer than its entrants", len(ds) == n - 1, f"{len(ds)} duels for {n} entrants")
        once = [r for r in rows if r["application_id"] != t["winner"] and losses[r["application_id"]] != 1]
        check("Everyone but the champion lost exactly once, the champion never", not once and losses[t["winner"]] == 0, f"{len(once)} exceptions")
    ties = sum(1 for d in ds if d["a_total"] == d["b_total"])
    check("Every duel has a winner, and it is the one with the higher score", all(d["winner"] and (d["a_total"] == d["b_total"] or (d["winner"] == d["a"]) == (d["a_total"] > d["b_total"])) for d in ds),
          f"{sum(1 for d in ds if not d['winner'])} undecided; {ties} tied on score and settled by the tie-break rules (categories won, then seed)")
    bad = [d for d in ds if not sc.get(d["id"]) or any(not (0 <= c[k] <= 10) for c in sc[d["id"]] for k in ("a", "b"))]
    check("Every duel is scored in every category, 0 to 10", not bad, f"{len(bad)} duels with missing or out-of-range scores")
    pairs = [frozenset((d["a"], d["b"])) for d in ds]
    check("No pair of candidates was judged twice", len(pairs) == len(set(pairs)), f"{len(pairs) - len(set(pairs))} repeats")
    cvs = {a: p["cv"] for a, p in T._people(session, [e["application_id"] for e in t["entrants"]]).items()}
    cited = found = 0
    for r in session.execute(text("select m.a_application_id as a, m.b_application_id as b, t.text from tournament_turn t join tournament_match m on m.id=t.match_id "
                                  "where t.speaker='judge' and m.id = any(cast(:ids as uuid[]))"), {"ids": [d["id"] for d in ds]}):
        both = cvs.get(str(r.a), "") + " " + cvs.get(str(r.b), "")
        c, f = engine.check_quotes(r.text, both)
        cited, found = cited + c, found + f
    check("Evidence quotes are found word for word in the CVs", cited == 0 or found / cited >= 0.8,
          f"{found} of {cited} quoted fragments found in the CVs" + (f" ({round(100 * found / cited)}%); the rest are paraphrases or from the cut-down text the judges saw" if cited else ""))
    first = sum(1 for d in ds if d["winner"] == d["a"])
    check("Speaking first gives no big edge", ds and 0.4 <= first / len(ds) <= 0.6, f"Candidate A won {first} of {len(ds)} ({round(100 * first / max(len(ds), 1))}%)")
    agree = sum(1 for d in ds if d["summary"] and "Both orders agreed" in d["summary"])
    two = sum(1 for d in ds if d["summary"] and "calls" in d["summary"])
    if two:
        check("The two judge orders mostly agree", agree / two >= 0.7, f"{agree} of {two} duels agreed without a tie-break ({two - agree} needed a third call)")
    rated = [r for r in rows if r["rating"] is not None]
    if len(rated) > 2:
        by_rating = {r["application_id"]: i for i, r in enumerate(sorted(rated, key=lambda r: -r["rating"]), 1)}
        d2 = sum((r["place"] - by_rating[r["application_id"]]) ** 2 for r in rated if r["application_id"] in by_rating)
        m = len(rated)
        rho = 1 - 6 * d2 / (m * (m * m - 1))
        check("Knockout order agrees with the rating order", rho >= 0.6, f"rank correlation {rho:.2f} (1 = identical); a single knockout can seed luck into the order")
    junk = [r["name"] for r in rows if re.search(r"[0-9@|]", r["name"]) or len(r["name"].strip()) < 3 or r["name"].strip(".- ") == ""]
    check("Candidate names look like names", len(junk) <= n * 0.02, f"{len(junk)} of {n} look like phone numbers, emails or fragments, e.g. {', '.join(junk[:3])}")
    return out


# ───────────────────────── files ─────────────────────────
def xlsx(session, actor, tid) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    lb = leaderboard(session, actor, tid)
    names = {r["application_id"]: r["name"] for r in lb["rows"]}
    head = PatternFill("solid", fgColor="2F6B57")
    fill = {"A+": "FFE066", "A": "B2F2BB", "B": "D0EBFF", "C": "FFF3BF", "D": "FFE8CC", "E": "FFC9C9"}

    def sheet(ws, headers, rows, widths):
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), head, Alignment(wrap_text=True, vertical="center")
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    wb = Workbook()
    ws = wb.active
    ws.title = "Leaderboard"
    sheet(ws, ["Place", "Candidate", "Grade", "Result", "Wins", "Losses", "Duels", "Win rate", "Avg score for", "Avg score against",
               "Rating", "Rating low", "Rating high", "Seed", "Pre-tournament rank", "Tier"],
          [[r["place"], r["name"], r["grade"], r["result"], r["wins"], r["losses"], r["duels"], r["win_rate"], r["avg_for"], r["avg_against"],
            r["rating"], r["rating_lo"], r["rating_hi"], r["seed"], r["prior_rank"], r["tier"]] for r in lb["rows"]],
          [7, 36, 7, 18, 7, 8, 7, 9, 12, 14, 9, 10, 10, 6, 12, 10])
    for row in range(2, ws.max_row + 1):
        c = ws.cell(row, 3)
        c.fill = PatternFill("solid", fgColor=fill.get(c.value, "FFFFFF"))
        c.alignment = Alignment(horizontal="center")
    dt = duel_table(session, tid, names)
    cats = sorted({c["category"] for d in dt for c in d["categories"]})
    ws2 = wb.create_sheet("Duels")
    sheet(ws2, ["Stage", "Heat / label", "Candidate A", "Candidate B", "A score", "B score", "Margin", "Winner"] + [f"{c} A" for c in cats] +
          [f"{c} B" for c in cats] + ["Why (summary)", "Played in this run"],
          [[d["stage"], d["label"], d["a_name"], d["b_name"], d["a_total"], d["b_total"], d["margin"], d["winner_name"]] +
           [next((c["a"] for c in d["categories"] if c["category"] == k), None) for k in cats] +
           [next((c["b"] for c in d["categories"] if c["category"] == k), None) for k in cats] +
           [d["summary"], "yes" if d["own"] else "earlier run"] for d in dt],
          [7, 18, 34, 34, 9, 9, 9, 34] + [11] * (2 * len(cats)) + [80, 12])
    ws3 = wb.create_sheet("Grade key")
    sheet(ws3, ["Grade", "Meaning"], [[g["grade"], g["meaning"]] for g in lb["grades"]], [8, 50])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_text(session, actor, tid, sheet: str = "leaderboard") -> str:
    lb = leaderboard(session, actor, tid)
    out = io.StringIO()
    w = csv.writer(out)
    if sheet == "duels":
        names = {r["application_id"]: r["name"] for r in lb["rows"]}
        w.writerow(["stage", "label", "candidate_a", "candidate_b", "a_score", "b_score", "margin", "winner", "summary"])
        for d in duel_table(session, tid, names):
            w.writerow([d["stage"], d["label"], d["a_name"], d["b_name"], d["a_total"], d["b_total"], d["margin"], d["winner_name"], d["summary"]])
    else:
        w.writerow(["place", "candidate", "grade", "result", "wins", "losses", "duels", "win_rate", "avg_for", "avg_against", "rating"])
        for r in lb["rows"]:
            w.writerow([r["place"], r["name"], r["grade"], r["result"], r["wins"], r["losses"], r["duels"], r["win_rate"], r["avg_for"], r["avg_against"], r["rating"]])
    return "﻿" + out.getvalue()      # a byte-order mark so Excel opens it as UTF-8
