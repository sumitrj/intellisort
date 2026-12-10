from concurrent.futures import Future

import pytest

from sieve import llm
from sieve.intake.read import read_one
from sieve.intake.source import SourceFile
from sieve.positions.service import PositionService
from sieve.services import service_for
from sieve.tournament import engine, service
from sieve.tournament.bus import bus
from tests.test_intake import JD, make_pdf

BASE = "Security engineer with seven years of experience in cloud security, threat modelling and incident response."
CATS = [{"name": "Technical depth", "focus": "Hands-on engineering skill.", "weight": 2},
        {"name": "Leadership", "focus": "Leading people and incidents.", "weight": 1}]


# ───────── pure engine ─────────
def test_quote_checking_is_word_for_word():
    cv = "Led the SOC.  Reduced alerts by 64%\nusing Splunk."
    text = 'We "Reduced alerts by 64% using Splunk" and said “Founded a unicorn startup”, but also "short".'
    assert engine.check_quotes(text, cv) == (2, 1)                          # one found, one invented, "short" ignored


def test_score_line_parsing():
    assert engine.parse_scores("A solid case.\nSCORES: A=7.5 B=4") == ("A solid case.", 7.5, 4.0)
    assert engine.parse_scores("x\nscores: a=11 b=3")[1:] == (10.0, 3.0)          # clamped to 0-10, case-insensitive
    assert engine.parse_scores("no scores here") is None


def test_winner_rules_are_total_then_categories_then_seed():
    assert engine.decide(6.0, 5.0, [(6, 5)], False) == "A"
    assert engine.decide(5.0, 5.0, [(9, 1), (1, 8), (1, 8)], True) == "B"      # equal totals: B won more categories
    assert engine.decide(5.0, 5.0, [(5, 5)], True) == "A" and engine.decide(5.0, 5.0, [(5, 5)], False) == "B"


def fake_say(calls, judge_line="SCORES: A=8 B=5"):
    def say(speaker, category_id, system, user, max_tokens, cv=None):
        calls.append((speaker, category_id, system, user))
        return f"{speaker} speaks.\n{judge_line}" if speaker == "judge" else f"{speaker} speaks."
    return say


def test_match_flow_one_judge_per_category_and_blind_labels():
    cats = [engine.Category("c1", "Technical depth", "skill", 2), engine.Category("c2", "Leadership", "lead", 1)]
    calls, scored = [], []
    out = engine.play(engine.Side("A", "cv a"), engine.Side("B", "cv b"), "criteria", cats, 1, fake_say(calls),
                      lambda *a: scored.append(a))
    assert [c[0] for c in calls] == ["commentator", "A", "B", "judge", "A", "B", "judge", "commentator"]
    assert [c[1] for c in calls if c[0] == "judge"] == ["c1", "c2"]            # each category has its own judge
    assert out.winner == "A" and out.a_total == 8 and out.b_total == 5 and len(scored) == 2
    assert all("Candidate A" in c[2] or "Candidate B" in c[2] for c in calls if c[0] in ("A", "B"))
    b_turn = next(c for c in calls if c[0] == "B")
    assert "A speaks." in b_turn[2]                                           # B answers what A just said


def test_two_exchanges_make_more_advocate_turns():
    calls = []
    engine.play(engine.Side("A", "a"), engine.Side("B", "b"), "x", [engine.Category("c", "N", "f", 1)], 2, fake_say(calls))
    assert [c[0] for c in calls].count("A") == 2 and [c[0] for c in calls].count("B") == 2


def test_judge_that_forgets_the_score_line_is_asked_again(monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {"a": 3, "b": 9})
    out = engine.play(engine.Side("A", "a"), engine.Side("B", "b"), "x", [engine.Category("c", "N", "f", 1)], 1,
                      fake_say([], judge_line="I prefer B."))
    assert out.winner == "B" and out.scores["c"] == (3, 9, "B")


def test_fairness_guard_matches_whole_words_only():
    for fine in ("Manages high volumes of alerts and drives engagement", "Coverage of MITRE ATT&CK, message handling",
                 "Leadership of an incident bridge", "Wages, staging and storage costs"):
        service._check_fair(fine)
    for bad in ("Prefer younger candidates", "Gender balance", "an older person", "religious background", "Age"):
        with pytest.raises(service.TournamentError, match="about the job"):
            service._check_fair(bad)


def test_bracket_seeding_and_labels():
    assert service.seed_order(2) == [1, 2] and service.seed_order(4) == [1, 4, 2, 3]
    assert service.seed_order(3) == [1, 4, 2, 3] and service.seed_order(8) == [1, 8, 4, 5, 2, 7, 3, 6]
    assert [service.round_label(r, 3) for r in (1, 2, 3)] == ["Quarter-final", "Semi-final", "Final"]


# ───────── service, against the database ─────────
@pytest.fixture
def pool(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Tournament test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "years", "name": "Years", "description": "d", "type": "number", "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    batch = service_for("source_batch", session, user.id).create(role_id=rid, folder_link="x", total_files=3)
    apps = []
    for i, nm in enumerate(["Asha Rao", "Meera Iyer", "Karan Shah"]):
        app, _ = read_one(session, user.id, rid, batch.id, SourceFile(f"{i}.pdf", f"{i}.pdf", 1),
                          make_pdf(f"{nm}\n{nm.split()[0].lower()}@x.io\n{BASE} Candidate number {i}."))
        apps.append(str(app.id))
    return rid, apps


def test_create_validates_and_seeds(session, user, pool):
    rid, apps = pool
    with pytest.raises(service.TournamentError, match="between 2 and"):
        service.create(session, user.id, rid, None, "c", CATS, apps[:1])
    with pytest.raises(service.TournamentError, match="what should decide"):
        service.create(session, user.id, rid, None, "  ", CATS, apps)
    with pytest.raises(service.TournamentError, match="about the job"):
        service.create(session, user.id, rid, None, "Prefer younger candidates", CATS, apps)
    with pytest.raises(service.TournamentError, match="about the job"):
        service.create(session, user.id, rid, None, "ok", [{"name": "Gender fit", "focus": "x", "weight": 1}], apps)
    tid = service.create(session, user.id, rid, None, "Who is the stronger hire?", CATS, apps, 1)
    snap = service.snapshot(session, user.id, tid)
    assert [e["seed"] for e in snap["entrants"]] == [1, 2, 3] and snap["tournament"]["status"] == "draft"
    assert snap["tournament"]["by"] == user.name and [c["name"] for c in snap["categories"][1]] == ["Technical depth", "Leadership"]
    assert snap["versions"][0]["note"] == "created" and snap["tournament"]["criteria_version"] == 1


class Inline:
    """Runs submitted work on the spot, in this thread, so a whole tournament plays inside the test transaction."""
    def submit(self, fn, *a, **k):
        f: Future = Future()
        try:
            f.set_result(fn(*a, **k))
        except Exception as e:  # noqa: BLE001
            f.set_exception(e)
        return f


class Shared:
    def __init__(self, ses):
        self.ses = ses

    def __enter__(self):
        return self.ses

    def __exit__(self, *a):
        return False


@pytest.fixture
def inline(session, monkeypatch):
    monkeypatch.setattr(service, "Session", lambda engine: Shared(session))
    monkeypatch.setattr(service, "_coordinator", Inline())
    monkeypatch.setattr(service, "_pool", lambda: Inline())
    seen = []

    def fake_stream(system, user, max_tokens=400, temperature=0.6):
        seen.append((system, user))
        yield "Judged. " if "judge of the category" in system else "We ship. "
        yield "SCORES: A=8 B=5" if "judge of the category" in system else "“Candidate number” proves it."
    monkeypatch.setattr(service, "stream_text", fake_stream)
    return seen


def test_whole_tournament_plays_live_and_a_bye_goes_through(session, user, pool, inline):
    rid, apps = pool
    tid = service.create(session, user.id, rid, "Three-way", "Who is the stronger hire?", CATS, apps, 1)
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)

    assert snap["tournament"]["status"] == "done"
    top = snap["entrants"][0]["application_id"]
    assert snap["tournament"]["winner_application_id"] == top                      # seed 1: bye, then won the final
    assert [(m["round"], m["label"], m["state"]) for m in snap["matches"]] == [(1, "Semi-final", "done"), (2, "Final", "done")]
    final = snap["matches"][1]
    assert top in (final["a"]["application_id"], final["b"]["application_id"]) and final["winner_application_id"] == top
    assert final["a_total"] > final["b_total"] and len(final["scores"]) == 2 and final["criteria_version"] == 1
    speakers = [t["speaker"] for t in final["turns"]]
    assert speakers == ["commentator", "A", "B", "judge", "A", "B", "judge", "commentator"]
    assert final["turns"][1]["quotes_total"] == 1 and final["turns"][1]["quotes_verified"] == 1   # cited from the CV

    types = {e["type"] for e in bus.since(str(tid), 0)}
    assert {"turn_start", "delta", "turn_end", "score", "match", "tournament"} <= types
    assert bus.live_turns(str(tid)) == {} and bus.seq(str(tid)) > 0
    bus.forget(str(tid))


def test_judgement_becomes_feedback_and_a_new_criteria_version(session, user, pool, inline, monkeypatch):
    rid, apps = pool
    tid = service.create(session, user.id, rid, None, "Who is the stronger hire?", CATS, apps[:2], 1)
    service.start(session, user.id, tid)
    (m,) = service.snapshot(session, user.id, tid)["matches"]
    cat = service.snapshot(session, user.id, tid)["categories"][1][1]["id"]

    with pytest.raises(service.TournamentError, match="Judge a finished match"):
        service.propose_revision(session, user.id, tid)
    with pytest.raises(service.TournamentError, match="Pick A, B or tie"):
        service.judge(session, user.id, m["id"], "C", None, None)
    service.judge(session, user.id, m["id"], "B", "B led a real incident; that matters more than tooling.", None)
    service.judge(session, user.id, m["id"], "tie", None, cat)

    captured = {}

    def fake_json(system, prompt, schema, name="out", max_tokens=0):
        captured["prompt"] = prompt
        return {"rationale": "Raised leadership.", "criteria": "Prefer proven incident leadership over tooling breadth.",
                "categories": [{"name": "Leadership", "focus": "Led real incidents.", "weight": 3},
                               {"name": "Technical depth", "focus": "Hands-on skill.", "weight": 1}]}
    monkeypatch.setattr(service, "complete_json", fake_json)
    prop = service.propose_revision(session, user.id, tid)
    assert "led a real incident" in captured["prompt"] and "person_picked" in captured["prompt"]   # the judgement is the input
    assert prop["from"]["version"] == 1 and len(prop["feedback"]) == 2 and prop["categories"][0]["weight"] == 3

    with pytest.raises(service.TournamentError, match="about the job"):
        service.apply_revision(session, user.id, tid, "Prefer people of a certain religion", prop["categories"], None)
    out = service.apply_revision(session, user.id, tid, prop["criteria"], prop["categories"], "Recruiter preferred B")
    assert out == {"version": 2, "judgements_applied": 2}

    snap = service.snapshot(session, user.id, tid)
    assert snap["tournament"]["criteria_version"] == 2 and snap["tournament"]["criteria"].startswith("Prefer proven")
    assert [v["version"] for v in snap["versions"]] == [1, 2] and snap["versions"][1]["by"] == user.name
    assert snap["versions"][1]["note"] == "Recruiter preferred B" and snap["versions"][0]["criteria"] == "Who is the stronger hire?"
    assert snap["matches"][0]["criteria_version"] == 1                                 # the played match keeps its version
    assert {j["applied_in_version"] for j in snap["matches"][0]["judgements"]} == {2}
    assert [c["name"] for c in snap["categories"][2]] == ["Leadership", "Technical depth"]
    assert [c["name"] for c in snap["categories"][1]] == ["Technical depth", "Leadership"]   # version 1 is untouched
    with pytest.raises(service.TournamentError, match="Judge a finished match"):
        service.propose_revision(session, user.id, tid)                                # feedback is used up
    bus.forget(str(tid))


def test_matches_after_a_revision_use_the_new_version(session, user, pool, inline):
    rid, apps = pool
    tid = service.create(session, user.id, rid, None, "v1 criteria", CATS, apps, 1)
    service.apply_revision(session, user.id, tid, "v2 criteria", [{"name": "Only one", "focus": "f", "weight": 1}], "before play")
    service.start(session, user.id, tid)
    snap = service.snapshot(session, user.id, tid)
    assert {m["criteria_version"] for m in snap["matches"]} == {2}
    assert all(len(m["scores"]) == 1 for m in snap["matches"])
    bus.forget(str(tid))
