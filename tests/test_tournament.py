import re
from concurrent.futures import Future

import pytest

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

def as_plain(think):
    """The old tests' fake model writes a tagged script; the judge call just streams that text."""
    def plain(system, user, max_tokens=600, temperature=0.2):
        for _kind, piece in think(system, user):
            yield piece
    return plain

def test_quote_checking_is_word_for_word():
    cv = "Led the SOC.  Reduced alerts by 64%\nusing Splunk."
    text = 'We "Reduced alerts by 64% using Splunk" and said “Founded a unicorn startup”, but also "short".'
    assert engine.check_quotes(text, cv) == (2, 1)                          # one found, one invented, "short" ignored


def run_parser(text, n=2, step=None):
    p = engine.ScriptParser(n)
    evs = []
    for i in range(0, len(text), step or len(text)):
        evs += p.feed(text[i:i + (step or len(text))])
    evs += p.close()
    turns = [(e.speaker, e.category, e.text, e.scores) for e in evs if e.kind == "end"]
    return turns, p


SCRIPT = ("[A] We led the SOC.\n[B] We concede that; we ran the bridge.\n[JUDGE 1] A clear lead. A=8 B=5\n"
          "[A] We cut false positives.\n[B] Fair, but ours was larger.\n[JUDGE 2] Close. A=6.5 B=7\n")


def test_script_is_split_into_turns_with_categories_and_scores():
    turns, p = run_parser(SCRIPT)
    assert [(t[0], t[1]) for t in turns] == [("A", 0), ("B", 0), ("judge", 0), ("A", 1), ("B", 1), ("judge", 1)]
    assert turns[0][2] == "We led the SOC." and turns[3][2] == "We cut false positives."      # the tag is not part of the text
    assert turns[2][3] == (8.0, 5.0) and turns[5][3] == (6.5, 7.0) and p.scores == {0: (8.0, 5.0), 1: (6.5, 7.0)}


@pytest.mark.parametrize("step", [1, 2, 3, 7, 11])
def test_streaming_in_tiny_pieces_gives_the_same_turns(step):
    assert run_parser(SCRIPT, step=step)[0] == run_parser(SCRIPT)[0]           # tags split across chunks are still seen


def test_markdown_bullets_prefaces_and_wrapped_lines_are_tolerated():
    text = "Right, the match begins.\n* [A] We led the SOC and\n  ran the bridge.\n- [B]: We reply.\n**[JUDGE 1]** x A=9 B=2\n"
    turns, _ = run_parser(text, n=1)
    assert [t[0] for t in turns] == ["commentator", "A", "B", "judge"] and turns[3][2] == "x A=9 B=2"    # bold tags still count
    assert turns[1][2] == "We led the SOC and\n  ran the bridge."                # a line without a tag continues the turn


def test_judge_numbers_choose_the_category_and_extremes_are_clamped():
    turns, p = run_parser("[JUDGE 2] later one A=11 B=3\n[JUDGE 1] first A=4 B=4\n[JUDGE 9] odd A=1 B=2\n", n=2)
    assert [t[1] for t in turns] == [1, 0, 1] and p.scores[1] == (1.0, 2.0) and p.scores[0] == (4.0, 4.0)


def test_live_events_stream_text_before_the_turn_ends():
    p = engine.ScriptParser(1)
    evs = p.feed("[A] We led the") + p.feed(" SOC and")
    assert [e.kind for e in evs] == ["start", "delta", "delta"] and "".join(e.text for e in evs if e.kind == "delta") == "We led the SOC and"


def cats(*weights):
    return [engine.Category(f"c{i}", f"Cat {i}", "f", w) for i, w in enumerate(weights)]


def test_outcome_weights_categories_and_demands_every_judge():
    out = engine.outcome(cats(3, 1), {0: (8, 4), 1: (2, 9)})
    assert (out.a_total, out.b_total, out.winner) == (6.5, 5.25, "A") and out.scores["c1"][2] == "B"
    with pytest.raises(engine.EngineError, match="did not score: Cat 1"):
        engine.outcome(cats(1, 1), {0: (5, 5)})


def test_winner_rules_are_total_then_categories_then_seed():
    assert engine.decide(6.0, 5.0, [(6, 5)], False) == "A"
    assert engine.decide(5.0, 5.0, [(9, 1), (1, 8), (1, 8)], True) == "B"      # equal totals: B won more categories
    assert engine.decide(5.0, 5.0, [(5, 5)], True) == "A" and engine.decide(5.0, 5.0, [(5, 5)], False) == "B"


def test_the_prompt_is_one_call_with_blind_labels_and_depth():
    system, user = engine.build_prompt("Who leads better?", cats(3, 1), "CV one", "CV two", 1)
    assert "[A] then [B]" in system and "[JUDGE n]" in system and "Candidate A CV:\nCV one" in user
    assert "1. Cat 0 (counts ×3): f" in user and "2. Cat 1 (counts ×1): f" in user
    assert "[A], [B], [A], [B]" in engine.build_prompt("x", cats(1), "a", "b", 2)[0]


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
    monkeypatch.setattr(service, "_judge_pool", lambda: Inline())
    seen = []

    def fake_think(system, user, max_tokens=900, temperature=0.4):
        """Writes the match as a tagged script, as the real model does; seed order decides who the judges prefer."""
        seen.append((system, user))
        ranks = {x: int(re.search(rf"Candidate {x} CV:.*?Candidate\s+number\s+(\d+)", user, re.DOTALL).group(1)) for x in "AB"}
        for n in range(1, len(re.findall(r"^\d+\. ", user, re.MULTILINE)) + 1):
            yield "thinking", f"[A] We ship. “Candidate number {ranks['A']}” proves it.\n[B] We concede and reply.\n"
            yield "thinking", f"[JUDGE {n}] The stronger case won. A={9 - 1.2 * ranks['A']:.1f} B={9 - 1.2 * ranks['B']:.1f}\n"
        yield "answer", "Evidence decided it."
    monkeypatch.setattr(service, "stream_plain", as_plain(fake_think))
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
    one_call = ["commentator", "commentator", "judge", "commentator", "commentator", "judge", "commentator"]
    assert speakers == one_call * 2 + ["commentator"]                       # two judge calls (each order), then the closing line
    assert [t["seq"] for t in final["turns"]] == sorted(t["seq"] for t in final["turns"])
    assert final["turns"][-1]["text"].startswith("Candidate") and "over 2 calls" in final["turns"][-1]["text"]
    assert "Both orders agreed" in final["turns"][-1]["text"] and final["summary"] == final["turns"][-1]["text"]
    assert len(inline) == 4                                                 # two matches in the bracket, two calls each: no tie-break needed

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
