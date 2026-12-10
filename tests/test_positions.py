import pytest
from fastapi.testclient import TestClient

from sieve.api import app
from sieve.deps import get_session
from sieve.positions import wizards
from sieve.positions.service import PositionError, PositionService

JD = "Cloud Security Engineer. Secure AWS and Azure workloads. 5+ years, security cert preferred."
SPEC = {"key": "t_years", "name": "Years", "description": "Total years", "type": "number",
        "extraction_hint": None}


@pytest.fixture
def ps(session, user):
    return PositionService(session, user.id)


def test_create_and_jd_versions(ps):
    p = ps.create("Cloud Sec", JD)
    assert p["jd"]["version"] == 1 and p["draft"]["jd_version_id"] == p["jd"]["id"]
    p2 = ps.edit_jd(p["role"]["id"], JD + " Remote friendly.")
    assert p2["jd"]["version"] == 2


def test_parameters_reuse_and_version_in_registry(ps):
    rid = ps.create("R", JD)["role"]["id"]
    first = ps.set_parameters(rid, [SPEC])["draft"]["parameters"][0]
    same = ps.set_parameters(rid, [SPEC])["draft"]["parameters"][0]
    assert same["id"] == first["id"]                         # unchanged -> no new version
    edited = ps.set_parameters(rid, [{**SPEC, "description": "Years, summed"}])["draft"]["parameters"][0]
    assert edited["version"] == 2 and edited["parameter_id"] == first["parameter_id"]
    other = ps.create("Other role", JD)["role"]["id"]        # another role reuses the registry entry
    assert ps.set_parameters(other, [{**SPEC, "description": "Years, summed"}]
                             )["draft"]["parameters"][0]["id"] == edited["id"]


def test_freeze_needs_details_and_prompt(ps):
    rid = ps.create("R", JD)["role"]["id"]
    with pytest.raises(PositionError, match="at least one detail"):
        ps.freeze(rid)
    ps.set_parameters(rid, [SPEC])
    with pytest.raises(PositionError, match="email style"):
        ps.freeze(rid)


def test_freeze_builds_immutable_lens(ps, session):
    rid = ps.create("R", JD)["role"]["id"]
    ps.set_parameters(rid, [SPEC])
    ps.set_rules(rid, [wizards.to_rule({"kind": "weight", "param": "t_years", "op": ">=", "value": 5,
                                        "score": 3})])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.set_review_rules(rid, [{"check_text": "No salary talk"}])
    lens = ps.freeze(rid)
    assert lens["version"] == 1
    assert ps.get(rid)["role"]["current_lens_id"] == lens["id"]
    assert ps.freeze(rid)["version"] == 2                    # re-freeze -> next version, v1 untouched


def test_wizard_parameters_distrust_fake_reuse(ps, session, user, monkeypatch):
    rid = ps.create("R", JD)["role"]["id"]
    ps.set_parameters(rid, [SPEC])
    fake = {"parameters": [
        {"key": "t_years", "reuse": True, "name": "WRONG", "description": "x", "type": "text",
         "extraction_hint": None, "why": "w"},
        {"key": "ghost", "reuse": True, "name": "Ghost", "description": "x", "type": "text",
         "extraction_hint": None, "why": "w"}]}
    monkeypatch.setattr(wizards, "complete_json", lambda *a, **k: fake)
    out = wizards.suggest_parameters(session, user.id, rid)
    assert out[0]["reuse"] and out[0]["name"] == "Years"      # registry wins over model text
    assert not out[1]["reuse"]                                # unknown key is not a reuse


def test_wizard_rules_map_to_stored_shape(ps, session, user, monkeypatch):
    rid = ps.create("R", JD)["role"]["id"]
    ps.set_parameters(rid, [SPEC])
    fake = {"rules": [{"kind": "must_have", "param": "t_years", "op": ">=", "value": 5,
                       "score": None, "why": "JD says 5+"}]}
    monkeypatch.setattr(wizards, "complete_json", lambda *a, **k: fake)
    r = wizards.suggest_rules(session, user.id, rid)[0]
    assert r["effect"] == {"gate": True} and r["condition"]["param"] == "t_years" and r["why"]


def test_api_flow(session):
    app.dependency_overrides[get_session] = lambda: session
    c = TestClient(app)
    try:
        p = c.post("/positions", json={"title": "API role", "jd": JD}).json()
        rid = p["role"]["id"]
        assert c.post("/positions", json={"title": "x", "jd": "short"}).status_code == 422
        assert c.put(f"/positions/{rid}/parameters", json=[{**SPEC, "key": "Bad Key"}]).status_code == 422
        assert c.post(f"/positions/{rid}/freeze").status_code == 422     # friendly validation error
        assert c.put(f"/positions/{rid}/parameters", json=[SPEC]).status_code == 200
        assert c.put(f"/positions/{rid}/priorities", json=[
            {"kind": "weight", "param": "t_years", "op": ">=", "value": 5, "score": 3}]).status_code == 200
        c.put(f"/positions/{rid}/message-prompt", json={"template": "Hello {name}, thanks for applying."})
        assert c.post(f"/positions/{rid}/freeze").status_code == 201
        assert c.get(f"/positions/{rid}").json()["lens_versions"][0]["version"] == 1
    finally:
        app.dependency_overrides.clear()
