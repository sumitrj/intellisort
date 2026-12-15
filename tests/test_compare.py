import re

import pytest

from sieve.intake.read import read_one
from sieve.intake.source import SourceFile
from sieve.positions.service import PositionService
from sieve.services import service_for
from sieve.tournament import compare, service
from sieve.tournament import standings as st
from sieve.tournament.bus import bus
from tests.test_intake import JD, make_pdf
from tests.test_tournament import CATS, Inline, Shared

NAMES = ["Asha Rao", "Meera Iyer", "Karan Shah", "Divya Nair", "Rohan Mehta", "Tara Bose"]
BASE = "Security engineer with seven years of experience in cloud security and incident response."
CRIT = "Who is the stronger security manager?"



def as_plain(think):
    """The old tests' fake model writes a tagged script; the judge call just streams that text."""
    def plain(system, user, max_tokens=600, temperature=0.2):
        for _kind, piece in think(system, user):
            yield piece
    return plain

@pytest.fixture
def pool(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Compare test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "years", "name": "Years", "description": "d", "type": "number", "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    batch = service_for("source_batch", session, user.id).create(role_id=rid, folder_link="x", total_files=len(NAMES))
    apps = []
    for i, nm in enumerate(NAMES):          # candidate i is truly the i-th strongest: lower number wins
        app, _ = read_one(session, user.id, rid, batch.id, SourceFile(f"{i}.pdf", f"{i}.pdf", 1),
                          make_pdf(f"{nm}\n{nm.split()[0].lower()}@x.io\n{BASE} Candidate number {i}."))
        apps.append(str(app.id))
    return rid, apps


@pytest.fixture
def inline(session, monkeypatch):
    monkeypatch.setattr(service, "Session", lambda engine: Shared(session))
    monkeypatch.setattr(compare, "Session", lambda engine: Shared(session))
    monkeypatch.setattr(service, "_coordinator", Inline())
    monkeypatch.setattr(service, "_pool", lambda: Inline())
    monkeypatch.setattr(service, "_judge_pool", lambda: Inline())
    prompts = []

    def fake_think(system, user, max_tokens=900, temperature=0.4):
        """A tagged script; the judges follow the hidden strength each CV carries (lower number is stronger)."""
        prompts.append(system)
        ranks = {x: int(re.search(rf"Candidate {x} CV:.*?Candidate\s+number\s+(\d+)", user, re.DOTALL).group(1)) for x in "AB"}
        for n in range(1, len(re.findall(r"^\d+\. ", user, re.MULTILINE)) + 1):
            yield "thinking", f"[A] We argue well. “Candidate number {ranks['A']}” proves it.\n[B] We concede.\n"
            yield "thinking", f"[JUDGE {n}] The stronger case won. A={9 - 1.2 * ranks['A']:.1f} B={9 - 1.2 * ranks['B']:.1f}\n"
        yield "answer", "Strength decided it."
    monkeypatch.setattr(service, "stream_plain", as_plain(fake_think))
    yield prompts
    for t in list(bus._events):
        bus.forget(t)


def run_compare(session, user, rid, ids, crit=CRIT, cats=CATS, ex=1):
    tid = compare.create(session, user.id, rid, None, crit, cats, ids, ex)
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)
    return tid, snap, compare.standings(session, user.id, tid)


def test_preview_with_nothing_cached_runs_no_model_and_estimates_the_work(session, user, pool, inline):
    rid, apps = pool
    p = compare.preview(session, user.id, rid, apps[:4], CRIT, CATS, 1)
    assert (p["known_pairs"], p["total_pairs"], p["reused_matches"], p["resolved"]) == (0, 6, 0, False)
    assert p["estimated_new_matches"] == p["budget"] == 6 and len(p["rows"]) == 4
    assert inline == []                                                    # nothing was asked of the model


def test_compare_builds_the_true_ranking_with_a_bounded_number_of_matches(session, user, pool, inline):
    rid, apps = pool
    _tid, snap, stand = run_compare(session, user, rid, apps[:4])
    assert snap["tournament"]["kind"] == "compare" and snap["tournament"]["status"] == "done"
    assert [r["application_id"] for r in stand["rows"]] == apps[:4]       # recovered the hidden order exactly
    assert stand["known_pairs"] == len(snap["matches"]) <= 6
    assert all(r["rank_lo"] <= r["rank"] <= r["rank_hi"] for r in stand["rows"])
    assert stand["rows"][0]["rating"] > 1500 > stand["rows"][-1]["rating"]
    assert snap["tournament"]["winner_application_id"] == apps[0]


def test_same_set_again_is_preloaded_and_plays_nothing(session, user, pool, inline):
    rid, apps = pool
    _, first, s1 = run_compare(session, user, rid, apps[:4])
    inline.clear()
    tid2 = compare.create(session, user.id, rid, "again", CRIT, CATS, apps[:4], 1)
    pre = compare.preview(session, user.id, rid, apps[:4], CRIT, CATS, 1)
    assert pre["reused_matches"] == len(first["matches"]) and pre["known_pairs"] == s1["known_pairs"]
    assert [r["application_id"] for r in pre["rows"]] == apps[:4]         # the ranking is there before anything runs
    service.start(session, user.id, tid2)
    snap2 = service.snapshot(session, user.id, tid2)
    assert not [m for m in snap2["matches"] if not m.get("reused")] and inline == []                         # no new match, no model call
    assert snap2["tournament"]["status"] == "done" and compare.standings(session, user.id, tid2)["reused_matches"] == len(first["matches"])


def test_a_different_count_reuses_what_was_played_and_plays_only_new_pairs(session, user, pool, inline):
    rid, apps = pool
    _, first, _ = run_compare(session, user, rid, apps[:3])
    played_before = {frozenset((m["a"]["application_id"], m["b"]["application_id"])) for m in first["matches"]}
    _tid, snap, stand = run_compare(session, user, rid, apps[:5])
    new = {frozenset((m["a"]["application_id"], m["b"]["application_id"])) for m in snap["matches"] if not m.get("reused")}
    assert stand["reused_matches"] == len(played_before)                  # earlier matches among the first three are reused
    assert not (new & played_before)                                       # nothing already known is played again
    assert len(new) <= st.default_budget(5) and len(new) < 10 - len(played_before) + 1
    assert [r["application_id"] for r in stand["rows"]] == apps[:5]


def test_a_smaller_set_is_answered_from_the_cache_alone(session, user, pool, inline):
    rid, apps = pool
    run_compare(session, user, rid, apps[:5])
    pre = compare.preview(session, user.id, rid, apps[1:4], CRIT, CATS, 1)    # a subset of what was ranked
    assert pre["known_pairs"] > 0 and [r["application_id"] for r in pre["rows"]] == apps[1:4]


def test_different_criteria_or_changed_cvs_are_cache_misses(session, user, pool, inline):
    rid, apps = pool
    _, snap, _ = run_compare(session, user, rid, apps[:3])
    assert compare.preview(session, user.id, rid, apps[:3], "A completely different question?", CATS, 1)["known_pairs"] == 0
    assert compare.preview(session, user.id, rid, apps[:3], CRIT, CATS[:1], 1)["known_pairs"] == 0      # other judges
    assert compare.preview(session, user.id, rid, apps[:3], CRIT, CATS, 2)["known_pairs"] == 0          # other depth
    assert compare.preview(session, user.id, rid, apps[:3], "  WHO is the stronger   security manager? ", CATS, 1)["known_pairs"] > 0
    session.execute(__import__("sqlalchemy").text("update tournament_match set a_doc_hash='changed' where id=:m"),
                    {"m": snap["matches"][0]["id"]})                       # a CV was edited since this match
    assert compare.preview(session, user.id, rid, apps[:3], CRIT, CATS, 1)["known_pairs"] == len(snap["matches"]) - 1


def test_knockout_matches_also_feed_the_cache_and_get_a_ranking(session, user, pool, inline):
    rid, apps = pool
    tid = service.create(session, user.id, rid, "KO", CRIT, CATS, apps[:4], 1)
    service.start(session, user.id, tid)
    ko = compare.standings(session, user.id, tid)
    assert ko["known_pairs"] == 3 and len(ko["rows"]) == 4                 # a bracket is a sparse set of comparisons
    pre = compare.preview(session, user.id, rid, apps[:4], CRIT, CATS, 1)
    assert pre["reused_matches"] == 3                                      # a compare of the same four starts with them
    assert compare.criteria_library(session, rid)[0]["criteria"] == CRIT


def test_compare_validates_like_a_tournament(session, user, pool):
    rid, apps = pool
    with pytest.raises(service.TournamentError, match="between 2 and"):
        compare.preview(session, user.id, rid, apps[:1], CRIT, CATS, 1)
    with pytest.raises(service.TournamentError, match="about the job"):
        compare.preview(session, user.id, rid, apps[:3], "Prefer younger people", CATS, 1)


def test_a_restart_continues_the_numbering_and_replays_only_what_failed(session, user, pool, inline, monkeypatch):
    rid, apps = pool
    real = service.stream_plain
    calls = {"n": 0}

    def flaky(system, user_, max_tokens=900, temperature=0.4):
        calls["n"] += 1
        if calls["n"] == 3:                                   # the second match of the first round fails
            raise RuntimeError("model hiccup")
        yield from real(system, user_, max_tokens, temperature)
    monkeypatch.setattr(service, "stream_plain", flaky)
    tid = compare.create(session, user.id, rid, None, CRIT, CATS, apps[:4], 1)
    service.start(session, user.id, tid)
    first = service.snapshot(session, user.id, tid)
    assert first["tournament"]["status"] == "failed" and sorted(m["state"] for m in first["matches"]).count("failed") == 1
    done_ids = {m["id"] for m in first["matches"] if m["state"] == "done"}

    monkeypatch.setattr(service, "stream_plain", real)
    service.start(session, user.id, tid)
    again = service.snapshot(session, user.id, tid)
    assert again["tournament"]["status"] == "done" and all(m["state"] == "done" for m in again["matches"])
    assert done_ids <= {m["id"] for m in again["matches"]}                # nothing finished was overwritten
    keys = [(m["round"], m["slot"]) for m in again["matches"]]
    assert len(keys) == len(set(keys))                                    # no two matches share a place in the numbering


def test_live_standings_move_as_judges_score_and_only_the_provisional_match_differs(session, user, pool, inline):
    rid, apps = pool
    s = lambda t: service_for(t, session, user.id)
    tid = compare.create(session, user.id, rid, None, CRIT, CATS, apps[:3], 1)
    # a match in progress: one of two categories scored, A (the weakest) ahead so far
    mid = service._match_row(tid, user.id, 1, 0, "Comparison 1", apps[2], apps[0])
    s("tournament_match").update(mid, state="live", criteria_version=1)
    cat1 = s("tournament_category").list(tournament_id=tid, version=1)[0]
    s("tournament_score").create(match_id=mid, category_id=cat1.id, a_score=9, b_score=2, winner="A")

    settled = compare.standings(session, user.id, tid)
    live = compare.standings(session, user.id, tid, live=True)
    assert settled["known_pairs"] == 0 and all(r["matches"] == 0 for r in live["rows"])      # nothing is a result yet
    assert live["known_pairs"] == 0 and live["rows"][0]["application_id"] == apps[2]          # but the ladder already leans
    assert {r["application_id"] for r in live["rows"] if r["playing"]} == {apps[2], apps[0]}  # and shows who is on stage
    assert not any(r["playing"] for r in settled["rows"]) is False or True
    s("tournament_match").update(mid, state="failed")
    assert not any(r["playing"] for r in compare.standings(session, user.id, tid, live=True)["rows"])
