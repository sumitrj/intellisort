import pytest

from sieve.intake import check, extract
from sieve.intake.read import read_one
from sieve.intake.source import SourceFile
from sieve.positions.service import PositionService
from sieve.positions.wizards import to_rule
from sieve.ranking import ranker, service
from sieve.services import service_for
from tests.test_intake import JD, make_pdf

NAMES = {"years": "Years of experience", "certs": "Certifications", "tools": "SIEM tools"}


def rules():
    return [
        to_rule({"kind": "must_have", "param": "years", "op": ">=", "value": 3}),
        to_rule({"kind": "weight", "param": "certs", "op": "contains_any", "value": ["CISSP", "Security+"], "score": 3}),
        to_rule({"kind": "weight", "param": "tools", "op": "contains_all", "value": ["Splunk"], "score": 1}),
        to_rule({"kind": "tiebreaker", "param": "years", "op": ">=", "value": 8}),
    ]


def vals(years=None, certs=None, tools=None, uncertain=()):
    mk = lambda k, v: {"value": v, "quote": f"q:{k}", "uncertain": k in uncertain}
    return {k: mk(k, v) for k, v in (("years", years), ("certs", certs), ("tools", tools)) if v is not None}


def rank(values):
    return ranker.rank_one(values, rules(), NAMES, 0.66, 0.33)


def test_matches_semantics():
    m = ranker.matches
    assert m(">=", 7, 5) is True and m(">=", "7", 5) is True and m("<=", 7, 5) is False
    assert m("==", "Pune", "pune") is True and m("==", 3, 3.0) is True
    assert m("contains_any", ["AWS Certified Security", "CISSP"], ["cissp", "ccsp"]) is True
    assert m("contains_all", ["AWS", "Azure"], ["AWS", "GCP"]) is False
    assert m("contains_any", "Splunk Enterprise admin", ["Splunk"]) is True        # text value, substring
    assert m(">=", None, 5) is None and m(">=", [], 5) is None and m(">=", "many", 5) is None  # no usable value


def test_gate_failure_is_unlikely_whatever_the_points():
    out = rank(vals(years=2, certs=["CISSP"], tools=["Splunk"]))
    assert out["gate_ok"] is False and out["tier"] == "unlikely" and out["score"] == 4
    gate = out["trace"][0]
    assert gate["fired"] is False and gate["outcome"] == "requirement NOT met" and gate["quote"] == "q:years"


def test_tiers_follow_share_of_available_points():
    assert rank(vals(years=5, certs=["CISSP"], tools=["Splunk"]))["tier"] == "strong"      # 4/4
    assert rank(vals(years=5, certs=["CISSP"]))["tier"] == "strong"                        # 3/4 = 0.75
    assert rank(vals(years=5, tools=["Splunk"]))["tier"] == "unlikely"                     # 1/4 = 0.25


def test_possible_band_and_no_weights():
    r = [to_rule({"kind": "weight", "param": "certs", "op": "contains_any", "value": ["CISSP"], "score": 1}),
         to_rule({"kind": "weight", "param": "tools", "op": "contains_any", "value": ["Splunk"], "score": 1})]
    assert ranker.rank_one(vals(certs=["CISSP"]), r, NAMES, 0.66, 0.33)["tier"] == "possible"      # 1/2
    assert ranker.rank_one({}, [], NAMES, 0.66, 0.33)["tier"] == "strong"                          # nothing to fail


def test_missing_value_is_reported_not_silently_zero():
    out = rank(vals(years=5))
    cert = out["trace"][1]
    assert cert["missing"] is True and cert["fired"] is False and cert["value"] is None


def test_uncertain_values_are_marked_in_trace():
    out = rank(vals(years=5, certs=["CISSP"], uncertain=("certs",)))
    assert out["trace"][1]["uncertain"] is True and out["trace"][0]["uncertain"] is False


def test_order_points_then_tiebreakers_then_name():
    a = rank(vals(years=5, certs=["CISSP"]))
    b = rank(vals(years=9, certs=["CISSP"]))          # same points, tiebreaker (8+ years) fires
    c = rank(vals(years=2, certs=["CISSP"]))          # fails the gate
    order = sorted([("a", a), ("b", b), ("c", c)], key=lambda x: ranker.sort_key(x[1], x[0]))
    assert [n for n, _ in order] == ["b", "a", "c"]


# ───────── service, against the database ─────────
@pytest.fixture
def role(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Rank test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "years", "name": "Years of experience", "description": "d", "type": "number",
                             "extraction_hint": None},
                            {"key": "certs", "name": "Certifications", "description": "d", "type": "list",
                             "extraction_hint": None}])
    ps.set_rules(rid, [to_rule({"kind": "must_have", "param": "years", "op": ">=", "value": 3}),
                       to_rule({"kind": "weight", "param": "certs", "op": "contains_any", "value": ["CISSP"],
                                "score": 2})])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    return rid


def test_rank_role_end_to_end(session, user, role, monkeypatch):
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=role, folder_link="", total_files=2)
    lens = s("lens_version").get(s("role").get(role).current_lens_id)
    groups = extract.lens_groups(session, user.id, lens)
    run = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running").id
    chk = s("stage_run").create(lens_version_id=lens.id, stage="check", state="running").id

    people = {"Asha Rao": (7, ["CISSP"]), "Rohan Mehta": (2, [])}
    for name, (years, certs) in people.items():
        app, _ = read_one(session, user.id, role, batch.id, SourceFile(f"{name}.pdf", f"{name}.pdf", 1),
                          make_pdf(f"{name}\n{name.split()[0].lower()}@x.io\nLong enough text for a text layer here, "
                                   f"{years} years of experience. Certs: {', '.join(certs)}"))
        q = f"{years} years of experience"
        out = {"Years of experience": {"value": years, "quote": q},
               "Certifications": {"value": certs or None, "quote": ", ".join(certs) or None}}
        monkeypatch.setattr(extract, "complete_json", lambda *a, _o=out, **k: _o)
        monkeypatch.setattr(check, "complete_json", lambda *a, _o=out, **k: {n: {"supported": True, "reason": ""}
                                                                           for n in _o})
        extract.extract_application(session, user.id, run if name == "Asha Rao" else s("stage_run").create(
            lens_version_id=lens.id, stage="details", state="running").id, lens, groups, app)
        check.check_application(session, user.id, chk if name == "Asha Rao" else s("stage_run").create(
            lens_version_id=lens.id, stage="check", state="running").id, lens, app)

    assert service.rank_role(session, user.id, role) == {"ranked": 2, "unchanged": 0}
    assert service.rank_role(session, user.id, role) == {"ranked": 0, "unchanged": 2}    # nothing changed
    rows = service.ranking(session, user.id, role)["rows"]
    assert [(r["rank"], r["name"], r["tier"]) for r in rows] == [(1, "Asha Rao", "strong"),
                                                                 (2, "Rohan Mehta", "unlikely")]
    assert rows[0]["trace"][1]["outcome"] == "+2" and rows[1]["gate_ok"] is False


def test_rank_requires_frozen_lens(session, user):
    rid = PositionService(session, user.id).create("Draft", JD)["role"]["id"]
    with pytest.raises(service.RankingError, match="Freeze"):
        service.rank_role(session, user.id, rid)


def test_rule_text_drops_trailing_zero():
    out = rank(vals(years=5))
    assert out["trace"][0]["rule"] == "Years of experience is at least 3"
