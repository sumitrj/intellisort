import itertools

import pytest
from sqlalchemy import text

from sieve.positions.wizards import to_rule
from sieve.ranking import service as ranking
from sieve.services import service_for
from sieve.tournament import compare, compete, service
from sieve.tournament.compete import clean_selection, form_heats, goes_through, plan
from tests.test_compare import CATS, CRIT, NAMES, Shared, inline, pool  # noqa: F401
from tests.test_intake import JD  # noqa: F401

# ───────── the shape of a competition ─────────

def as_plain(think):
    """The old tests' fake model writes a tagged script; the judge call just streams that text."""
    def plain(system, user, max_tokens=600, temperature=0.2):
        for _kind, piece in think(system, user):
            yield piece
    return plain

def test_snake_heats_spread_strength_and_balance_sizes():
    assert form_heats(list(range(8)), 4) == [[0, 3, 4, 7], [1, 2, 5, 6]]
    assert [len(h) for h in form_heats(list(range(7)), 3)] == [3, 2, 2]
    assert form_heats([5, 6, 7], 4) == [[5, 6, 7]]                       # fits in one group: that is the final
    assert sorted(x for h in form_heats(list(range(13)), 4) for x in h) == list(range(13))


def test_advancement_never_lets_everyone_through():
    assert [goes_through(s, 2) for s in (4, 3, 2, 1)] == [2, 2, 1, 1]
    assert goes_through(5, 9) == 4


@pytest.mark.parametrize("n,k,m,duels", [(8, 2, 1, 7), (9, 3, 1, 12), (16, 4, 2, 42), (3, 2, 1, 2), (2, 2, 1, 1), (5, 6, 1, 10)])
def test_plan_counts_duels_and_always_ends_in_one_final(n, k, m, duels):
    stages = plan(n, k, m)
    assert sum(s["duels"] for s in stages) == duels
    assert [s["final"] for s in stages] == [False] * (len(stages) - 1) + [True]
    assert all(b["entering"] < a["entering"] for a, b in itertools.pairwise(stages))   # always shrinks


def test_a_match_size_of_two_is_a_knockout_and_bigger_sizes_play_more_per_group():
    assert plan(8, 2, 1)[0]["heats"] == [2, 2, 2, 2] and plan(8, 4, 2)[0]["heats"] == [4, 4]
    assert plan(8, 4, 2)[0]["duels"] == 12                                  # everyone in a group faces everyone


# ───────── the host's entry rules ─────────
def test_selection_rules_are_validated():
    assert clean_selection(None) == {"tiers": [], "rules": [], "top": None, "clear_only": False, "include": [], "exclude": []}
    assert clean_selection({"rules": [{"param": "years", "op": ">=", "value": "5"}]})["rules"][0]["value"] == 5.0
    assert clean_selection({"rules": [{"param": "certs", "op": "contains_any", "value": "CISSP, CISM"}]})["rules"][0]["value"] == ["CISSP", "CISM"]
    for bad in ({"rules": [{"param": "years", "op": ">=", "value": "many"}]}, {"rules": [{"param": "", "op": ">="}]},
                {"rules": [{"param": "x", "op": "~", "value": 1}]}, {"top": 1}, {"rules": [{"param": "c", "op": "contains_all", "value": " , "}]}):
        with pytest.raises(service.TournamentError):
            clean_selection(bad)


def seed_details(session, user, rid, apps, years):
    """Give each candidate an extracted 'years' value, as the details step would."""
    s = lambda t: service_for(t, session, user.id)
    lens = s("lens_version").get(s("role").get(rid).current_lens_id)
    pv = s("lens_parameter").list(lens_version_id=lens.id)[0].parameter_version_id
    run = s("stage_run").create(lens_version_id=lens.id, stage="details", state="done")
    for a, y in zip(apps, years, strict=True):
        app = s("application").get(a)
        dv = s("document_version").latest(s("document").list(candidate_id=app.candidate_id)[0].id)
        item = s("run_item").create(stage_run_id=run.id, application_id=a, state="done", inputs_hash=f"h{a}", attempts=1)
        if y is not None:
            s("result").create(run_item_id=item.id, parameter_version_id=pv, document_version_id=dv.id, kind="value", value=y,
                               evidence_quote=f"{y} years", inputs_hash=f"h{a}")


def test_selection_filters_by_rules_tiers_top_and_host_overrides(session, user, pool):  # noqa: F811
    from sieve.positions.service import PositionService
    rid, apps = pool
    ps = PositionService(session, user.id)
    ps.set_parameters(rid, [{"key": "years", "name": "Years", "description": "d", "type": "number", "extraction_hint": None}])
    ps.set_rules(rid, [to_rule({"kind": "weight", "param": "years", "op": ">=", "value": 5, "score": 3})])
    ps.freeze(rid)
    seed_details(session, user, rid, apps, [12, 9, 7, 3, None, 6])
    ranking.rank_role(session, user.id, rid)

    everyone = compete.select(session, user.id, rid, {})
    assert {r["application_id"] for r in everyone["selected"][:4]} == {apps[0], apps[1], apps[2], apps[5]}   # those with points first
    assert [r["rank"] for r in everyone["selected"]] == sorted(r["rank"] for r in everyone["selected"])      # in rank order
    rule = compete.select(session, user.id, rid, {"rules": [{"param": "years", "op": ">=", "value": 6}]})
    assert {r["application_id"] for r in rule["selected"]} == {apps[0], apps[1], apps[2], apps[5]}
    reasons = {r["name"]: r["why"][0] for r in rule["excluded"]}
    assert "found 3" in reasons[NAMES[3]] and "not found in the CV" in reasons[NAMES[4]]      # says why, and distinguishes missing
    top = compete.select(session, user.id, rid, {"rules": [{"param": "years", "op": ">=", "value": 6}], "top": 2})
    assert [r["application_id"] for r in top["selected"]] == [apps[0], apps[2]]     # equal rank: ties go alphabetically (Asha, Karan)
    assert any("outside the top 2" in r["why"][0] for r in top["excluded"])
    host = compete.select(session, user.id, rid, {"rules": [{"param": "years", "op": ">=", "value": 6}],
                                                  "include": [apps[3]], "exclude": [apps[0]]})
    got = {r["application_id"]: r["why"] for r in host["selected"]}
    assert apps[3] in got and got[apps[3]] == ["added by the host"] and apps[0] not in got
    tiers = compete.select(session, user.id, rid, {"tiers": ["strong"]})
    assert all(r["tier"] == "strong" for r in tiers["selected"]) and len(tiers["selected"]) < 6


# ───────── playing a competition ─────────
@pytest.fixture
def inline_c(inline, session, monkeypatch):  # noqa: F811
    monkeypatch.setattr(compete, "Session", lambda engine: Shared(session))
    return inline


def host(session, user, rid, k, m, spec=None, crit=CRIT, name="Open"):
    tid = compete.create(session, user.id, rid, name, spec or {}, k, m, crit, CATS, 1)
    service.start(session, user.id, tid)
    return tid, service.snapshot(session, user.id, tid)


def test_validation_of_the_format_and_the_field(session, user, pool, inline_c):  # noqa: F811
    rid, apps = pool
    with pytest.raises(service.TournamentError, match="between 2 and 6"):
        compete.create(session, user.id, rid, None, {}, 7, 1, CRIT, CATS)
    with pytest.raises(service.TournamentError, match="Advance between 1 and 2"):
        compete.create(session, user.id, rid, None, {}, 3, 3, CRIT, CATS)
    with pytest.raises(service.TournamentError, match="fewer than 2"):
        compete.create(session, user.id, rid, None, {"include": [apps[0]], "tiers": ["strong"]}, 2, 1, CRIT, CATS)


def test_knockout_size_two_runs_a_bracket_of_duels(session, user, pool, inline_c):  # noqa: F811
    rid, apps = pool
    _tid, snap = host(session, user, rid, 2, 1, {"include": apps[:4], "top": 4})
    assert snap["tournament"]["kind"] == "competition" and snap["tournament"]["status"] == "done"
    assert snap["tournament"]["winner_application_id"] == apps[0]               # hidden strength: lower number wins
    assert len(snap["matches"]) == 3 and snap["competition"]["match_size"] == 2


def test_match_groups_of_three_play_everyone_in_the_group_and_advance_the_best(session, user, pool, inline_c):  # noqa: F811
    rid, apps = pool
    _tid, snap = host(session, user, rid, 3, 1)
    assert snap["tournament"]["status"] == "done" and snap["tournament"]["winner_application_id"] == apps[0]
    labels = sorted({m["label"] for m in snap["matches"]})
    assert labels == ["Stage 1 · Heat 1", "Stage 1 · Heat 2", "Stage 2 · Heat 1"]
    assert len(snap["matches"]) == 7                                              # 3 + 3 duels, then the final of two
    heats = {(h["stage"], h["heat"]): h for h in snap["competition"]["heats"]}
    assert set(heats) == {(1, 1), (1, 2), (2, 1)} and len(heats[(1, 1)]["rows"]) == 3
    assert [r["advanced"] for r in heats[(1, 1)]["rows"]] == [True, False, False]   # one goes through per group
    assert heats[(2, 1)]["rows"][0]["application_id"] == apps[0]
    assert all(m["heat"] in (1, 2) for m in snap["matches"])


def test_duels_already_played_are_never_replayed_across_stages_or_competitions(session, user, pool, inline_c):  # noqa: F811
    rid, apps = pool
    _, first = host(session, user, rid, 4, 2, name="First")                        # 6 candidates, groups of 3, two advance each
    played = len(first["matches"])
    assert played == 6 + 4                                                         # the final group reuses two stage-1 duels
    inline_c.clear()
    tid2, second = host(session, user, rid, 4, 2, name="Second")                   # the same competition again
    assert not [m for m in second["matches"] if not m.get("reused")] and inline_c == []                              # everything came from the cache
    assert compare.standings(session, user.id, tid2)["reused_matches"] == played
    assert second["tournament"]["winner_application_id"] == apps[0]


def test_a_different_match_size_reuses_the_duels_it_shares(session, user, pool, inline_c):  # noqa: F811
    rid, _apps = pool
    host(session, user, rid, 6, 1, name="One big group")                           # all 15 duels
    tid, snap = host(session, user, rid, 2, 1, name="Knockout")                    # a knockout needs only some of them
    assert not [m for m in snap["matches"] if not m.get("reused")] and snap["tournament"]["status"] == "done"
    assert compare.standings(session, user.id, tid)["reused_matches"] >= 5


def test_preview_shows_the_field_the_plan_and_what_is_cached(session, user, pool, inline_c):  # noqa: F811
    rid, _apps = pool
    p = compete.preview(session, user.id, rid, {}, 3, 1, CRIT, CATS, 1)
    assert len(p["selected"]) == 6 and p["total_duels"] == 7 and p["cached_duels"] == 0 and p["minutes"] > 0
    host(session, user, rid, 3, 1)
    q = compete.preview(session, user.id, rid, {}, 3, 1, CRIT, CATS, 1)
    assert q["cached_duels"] == 6 and q["minutes"] == 0                            # stage one is fully known
    assert compete.preview(session, user.id, rid, {"top": 3}, 3, 1)["plan"][0]["final"] is True
    with pytest.raises(service.TournamentError):
        compete.preview(session, user.id, rid, {}, 3, 5)


def test_a_failed_duel_stops_the_competition_and_a_restart_replays_only_it(session, user, pool, inline_c, monkeypatch):  # noqa: F811
    rid, apps = pool
    real = service.stream_plain
    calls = {"n": 0}

    def flaky(system, user_, max_tokens=900, temperature=0.4):
        calls["n"] += 1
        if calls["n"] == 3:                                   # the second duel's model call fails
            raise RuntimeError("model hiccup")
        yield from real(system, user_, max_tokens, temperature)
    monkeypatch.setattr(service, "stream_plain", flaky)
    tid = compete.create(session, user.id, rid, "Flaky", {"include": apps[:3], "top": 3}, 3, 1, CRIT, CATS, 1)
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)
    assert snap["tournament"]["status"] == "failed" and any(m["state"] == "failed" for m in snap["matches"])
    done_before = [m["id"] for m in snap["matches"] if m["state"] == "done"]
    monkeypatch.setattr(service, "stream_plain", real)
    service.start(session, user.id, tid)
    snap2 = service.snapshot(session, user.id, tid)
    assert snap2["tournament"]["status"] == "done" and all(m["id"] in [x["id"] for x in snap2["matches"]] for m in snap["matches"])
    assert all(next(x for x in snap2["matches"] if x["id"] == i)["state"] == "done" for i in done_before)
    assert session.execute(text("select count(*) from tournament_match where tournament_id=:t"), {"t": tid}).scalar() == 3


def test_clear_only_admits_just_the_candidates_whose_details_are_confident(session, user, pool):  # noqa: F811
    from sieve.positions.service import PositionService
    rid, apps = pool
    ps = PositionService(session, user.id)
    ps.set_parameters(rid, [{"key": "years", "name": "Years", "description": "d", "type": "number", "extraction_hint": None}])
    ps.freeze(rid)
    seed_details(session, user, rid, apps, [12, 9, 7, 3, None, 6])
    s = lambda t: service_for(t, session, user.id)
    lens_id = s("role").get(rid).current_lens_id
    chk = s("stage_run").create(lens_version_id=lens_id, stage="check", state="done")
    for a, state in ((apps[0], "done"), (apps[1], "flagged"), (apps[2], "done")):     # 3 and 4 and 5: never checked
        s("run_item").create(stage_run_id=chk.id, application_id=a, state=state, inputs_hash=f"c{a}", attempts=1)

    out = compete.select(session, user.id, rid, {"clear_only": True})
    assert {r["application_id"] for r in out["selected"]} == {apps[0], apps[2]}
    why = {r["application_id"]: r["why"][0] for r in out["excluded"]}
    assert "flagged for review" in why[apps[1]] and "still being read or checked" in why[apps[3]]
    assert out["clear_total"] == 2 and out["pool_total"] == 6                       # the host can see how many are clear
    both = compete.select(session, user.id, rid, {"clear_only": True, "rules": [{"param": "years", "op": ">=", "value": 8}]})
    assert [r["application_id"] for r in both["selected"]] == [apps[0]]              # combines with the other rules
    forced = compete.select(session, user.id, rid, {"clear_only": True, "include": [apps[1]]})
    assert apps[1] in {r["application_id"] for r in forced["selected"]}              # a host override still wins
    assert compete.select(session, user.id, rid, {})["selected"] and len(compete.select(session, user.id, rid, {})["selected"]) == 6
