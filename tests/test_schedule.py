"""The scheduling step: neighbour rounds, the sorted-list certificate, and a scheduled run that ends with a proven order."""
import pytest
from sqlalchemy import text

from sieve.tournament import schedule, service
from tests.test_compare import CATS, CRIT, Shared, inline, pool  # noqa: F401
from tests.test_compete import inline_c  # noqa: F401


@pytest.fixture
def inline_s(inline_c, session, monkeypatch):  # noqa: F811
    monkeypatch.setattr(schedule, "Session", lambda engine: Shared(session))
    return inline_c


def test_rounds_pair_neighbours_without_anyone_playing_twice_and_skip_known_pairs():
    order = [3, 1, 4, 0, 2]
    r = schedule.adjacent_rounds(order, set())
    assert r == [[(3, 1), (4, 0)], [(1, 4), (0, 2)]]
    assert all(len({x for p in rnd for x in p}) == 2 * len(rnd) for rnd in r)                  # a round runs side by side
    assert schedule.adjacent_rounds(order, {frozenset((3, 1)), frozenset((1, 4))})[0] == [(4, 0)]
    assert schedule.adjacent_rounds(order, set(), "top", 2) == [[(3, 1)], [(1, 4)]]            # the top 2 places and the boundary below
    assert sum(len(x) for x in schedule.adjacent_rounds(list(range(271)), set())) == 270         # n-1 duels prove a full order


def test_certificate_counts_confirmed_disputed_and_open_neighbours():
    order = ["a", "b", "c", "d"]
    c = schedule.certificate(order, {frozenset("ab"): "a", frozenset("bc"): "c"})
    assert (c["confirmed"], c["disputed"], c["open"], c["sorted_proven"]) == (1, 1, 1, False) and c["disputed_pairs"] == [("b", "c")]
    assert schedule.certificate(order, {frozenset("ab"): "a", frozenset("bc"): "b", frozenset("cd"): "c"})["sorted_proven"]


def test_a_scheduled_run_proves_the_order_and_a_second_run_plays_nothing(session, user, pool, inline_s):  # noqa: F811
    rid, apps = pool
    pv = schedule.preview(session, user.id, rid, {}, CRIT, CATS, 1)
    assert pv["entrants"] == len(apps) and pv["first_pass_duels"] == len(apps) - 1 and pv["comparison"]["knockout_duels_for_the_winner_only"] == len(apps) - 1
    tid = schedule.create(session, user.id, rid, "Sorted", {}, CRIT, CATS, 1)
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)
    assert snap["tournament"]["status"] == "done" and snap["matches"] and all(m["label"].startswith("Pass ") for m in snap["matches"])
    from sieve.tournament import compare
    ms = compare.matches_of(session, tid)
    ids = [e["application_id"] for e in snap["entrants"]]
    order = [r["application_id"] for r in compare.standings(session, user.id, tid)["rows"]]
    winners = {frozenset((m["a"], m["b"])): (m["a"] if m["a_total"] > m["b_total"] else m["b"]) for m in ms}
    assert schedule.certificate(order, winners)["sorted_proven"] and set(order) == set(ids)
    again = schedule.preview(session, user.id, rid, {}, CRIT, CATS, 1)                    # now everything is known: nothing left to schedule
    assert again["first_pass_duels"] == 0 and again["already_confirmed"] == again["neighbour_pairs_to_prove"]


def test_top_goal_schedules_only_the_top_places(session, user, pool, inline_s):  # noqa: F811
    rid, apps = pool
    pv = schedule.preview(session, user.id, rid, {}, CRIT, CATS, 1, "top", 3)
    assert pv["first_pass_duels"] == 3 and pv["neighbour_pairs_to_prove"] == 3
    session.execute(text("select 1"))


def test_a_failed_duel_is_replayed_before_the_schedule_gives_up(session, user, pool, inline_s, monkeypatch):  # noqa: F811
    rid, _ = pool
    real, calls = service.stream_plain, {"n": 0}

    def flaky(system, user_, max_tokens=900, temperature=0.4):
        calls["n"] += 1
        if calls["n"] <= 4:                                           # the first duel's calls all fail: both attempts and the first replay
            raise RuntimeError("model hiccup")
        yield from real(system, user_, max_tokens, temperature)
    monkeypatch.setattr(service, "stream_plain", flaky)
    tid = schedule.create(session, user.id, rid, "Flaky", {}, CRIT, CATS, 1)
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)
    assert snap["tournament"]["status"] == "done" and all(m["state"] == "done" for m in snap["matches"])


def test_a_direct_result_between_neighbours_outranks_the_fitted_order():
    assert schedule.refine(["a", "b", "c"], {frozenset("ab"): "b"}) == ["b", "a", "c"]
    assert schedule.refine(["a", "b", "c"], {frozenset("ab"): "b", frozenset("ac"): "a", frozenset("bc"): "b"}) == ["b", "a", "c"]
