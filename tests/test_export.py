import io

from openpyxl import load_workbook

from sieve.tournament import export
from tests.test_compare import inline, pool  # noqa: F401
from tests.test_compete import host, inline_c  # noqa: F401


def played(session, user, pool, size=2):  # noqa: F811
    rid, apps = pool
    tid, snap = host(session, user, rid, size, 1, name="Knockout")
    return tid, snap, apps


def test_leaderboard_is_graded_and_the_champion_comes_first(session, user, pool, inline_c):  # noqa: F811
    tid, snap, _ = played(session, user, pool)
    lb = export.leaderboard(session, user.id, tid)
    rows = lb["rows"]
    assert len(rows) == len(snap["entrants"]) and [r["place"] for r in rows] == list(range(1, len(rows) + 1))
    assert rows[0]["application_id"] == snap["tournament"]["winner_application_id"] and rows[0]["grade"] == "A+" and rows[0]["result"] == "Champion"
    assert all(r["grade"] in {"A", "B", "C", "D", "E"} for r in rows[1:])
    assert sum(r["wins"] for r in rows) == sum(r["losses"] for r in rows) == lb["duel_count"]     # every duel has a winner and a loser


def test_head_to_head_explains_a_direct_duel_and_never_invents_evidence(session, user, pool, inline_c):  # noqa: F811
    tid, snap, _ = played(session, user, pool)
    d = next(m for m in snap["matches"] if m["state"] == "done" and m["winner_application_id"])
    a, b = d["a"]["application_id"], d["b"]["application_id"]
    h = export.headtohead(session, user.id, tid, a, b)
    assert h["kind"] == "direct" and h["duels"][0]["categories"] and h["duels"][0]["a_total"] != h["duels"][0]["b_total"]
    assert h["duels"][0]["turns"] and h["verdict"].endswith(".")
    flipped = export.headtohead(session, user.id, tid, b, a)["duels"][0]               # asked the other way round: same duel, mirrored
    assert flipped["a_total"] == h["duels"][0]["b_total"] and flipped["b_total"] == h["duels"][0]["a_total"]
    names = [e["application_id"] for e in snap["entrants"]]
    never = [(x, y) for x in names for y in names if x != y and not any({m["a"]["application_id"], m["b"]["application_id"]} == {x, y} for m in snap["matches"])]
    if never:
        out = export.headtohead(session, user.id, tid, *never[0])
        assert out["kind"] in {"profile", "model"} and out["can_play"]


def test_files_open_and_carry_the_same_numbers(session, user, pool, inline_c):  # noqa: F811
    tid, _snap, _ = played(session, user, pool)
    wb = load_workbook(io.BytesIO(export.xlsx(session, user.id, tid)))
    assert wb.sheetnames == ["Leaderboard", "Duels", "Grade key"]
    lb = export.leaderboard(session, user.id, tid)
    assert wb["Leaderboard"].max_row == len(lb["rows"]) + 1 and wb["Leaderboard"]["C2"].value == "A+"
    assert wb["Duels"].max_row == lb["duel_count"] + 1
    csv = export.csv_text(session, user.id, tid)
    assert csv.startswith("﻿place,candidate,grade") and len(csv.strip().splitlines()) == len(lb["rows"]) + 1


def never_met(snap):
    names = [e["application_id"] for e in snap["entrants"]]
    met = {frozenset((m["a"]["application_id"], m["b"]["application_id"])) for m in snap["matches"]}
    return next((x, y) for x in names for y in names if x != y and frozenset((x, y)) not in met)


def test_a_pair_that_never_met_gets_an_evidence_based_estimate_and_can_be_settled(session, user, pool, inline_c):  # noqa: F811
    from sieve.tournament import service
    tid, snap, _ = played(session, user, pool)
    a, b = never_met(snap)
    h = export.headtohead(session, user.id, tid, a, b)
    assert h["kind"] in {"profile", "model"} and h["can_play"] and "never met" in h["verdict"]
    if h["kind"] == "profile":
        assert h["profile"]["categories"] and all({"category", "a", "b"} <= c.keys() for c in h["profile"]["categories"])
        assert all(e["category"] and e["text"] and "Candidate " not in e["text"] for e in h["evidence"])    # judge words, in first person
    new = export.play_duel(session, user.id, tid, a, b)                      # settle it: a real duel under the same judges
    service.start(session, user.id, new)
    settled = export.headtohead(session, user.id, tid, a, b)
    assert settled["kind"] == "direct" and not settled["can_play"] and settled["duels"][0]["categories"]


def test_sanity_checks_pass_on_a_clean_tournament_and_catch_a_broken_one(session, user, pool, inline_c):  # noqa: F811
    from sqlalchemy import text
    tid, snap, _ = played(session, user, pool)
    checks = export.sanity(session, user.id, tid)
    assert checks and all({"check", "ok", "detail"} <= c.keys() for c in checks)
    bad = {c["check"] for c in checks if not c["ok"]}
    assert not (bad - {"Speaking first gives no big edge", "Knockout order agrees with the rating order", "Candidate names look like names"}), bad
    mid = next(m["id"] for m in snap["matches"] if m["state"] == "done")
    session.execute(text("delete from tournament_score where match_id=:m"), {"m": mid})               # a duel that lost its scores
    export._memo.clear()                                                                              # results are kept for a few seconds
    assert "Every duel is scored in every category, 0 to 10" in {c["check"] for c in export.sanity(session, user.id, tid) if not c["ok"]}


def test_every_candidate_has_a_profile_per_category(session, user, pool, inline_c):  # noqa: F811
    tid, _snap, _ = played(session, user, pool)
    lb = export.leaderboard(session, user.id, tid)
    names = {c["name"] for c in lb["categories"]}
    assert names and all(set(r["profile"]) == names for r in lb["rows"] if r["duels"])
    assert all(0 <= v <= 10 for r in lb["rows"] for v in r["profile"].values())
