import threading

import pytest
from sqlalchemy import text

from sieve.intake import check, duplicates, extract, runner
from sieve.intake import reset as reset_mod
from sieve.intake.read import read_one
from sieve.intake.source import LocalSource, SourceFile
from sieve.positions.service import PositionService
from sieve.positions.wizards import to_rule
from sieve.ranking import service as ranking
from sieve.services import service_for
from tests.test_intake import JD, make_pdf

JANE = make_pdf("Jane Doe\njane@x.io\n" + "Security engineer with seven years of experience in cloud security, threat modelling and incident response.")   # fixed bytes: re-reading it is a known file
BASE = "Security engineer with seven years of experience in cloud security, threat modelling and incident response."


@pytest.fixture
def role(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Reset test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "years", "name": "Years", "description": "d", "type": "number",
                             "extraction_hint": None}])
    ps.set_rules(rid, [to_rule({"kind": "weight", "param": "years", "op": ">=", "value": 5, "score": 2})])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    return rid


def populate(session, user, role, monkeypatch):
    """Two candidates (the same person twice, merged) plus a third, fully processed, ranked and mapped."""
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=role, folder_link="x", total_files=3)
    lens = s("lens_version").get(s("role").get(role).current_lens_id)
    groups = extract.lens_groups(session, user.id, lens)
    apps = []
    for i, data in enumerate((JANE, make_pdf(f"J Doe\njane@x.io\n{BASE} v2"),
                              make_pdf("Meera Iyer\nmeera@x.io\nPrincipal architect, twelve years of zero trust design work."))):
        app, _ = read_one(session, user.id, role, batch.id, SourceFile(f"c{i}.pdf", f"c{i}.pdf", 1), data)
        apps.append(app)
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"Years": {"value": 7, "quote": "seven years"}})
    monkeypatch.setattr(extract, "_norm", lambda t: "seven years " + t)       # quote check is not the point here
    monkeypatch.setattr(check, "complete_json", lambda *a, **k: {"Years": {"supported": True, "reason": ""}})
    for app in apps:
        dr = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running", batch_id=batch.id)
        cr = s("stage_run").create(lens_version_id=lens.id, stage="check", state="running", batch_id=batch.id)
        extract.extract_application(session, user.id, dr.id, lens, groups, app)
        check.check_application(session, user.id, cr.id, lens, app)
    ranking.rank_role(session, user.id, role)
    duplicates.detect(session, user.id, role)
    (pair,) = duplicates.listing(session, user.id, role)["open"]
    duplicates.merge(session, user.id, pair["id"], str(apps[0].candidate_id))
    return apps


def counts(session, role):
    q = lambda sql: session.execute(text(sql), {"r": role}).scalar()
    return {
        "apps": q("select count(*) from application where role_id=:r"),
        "runs": q("select count(*) from stage_run sr join lens_version lv on lv.id=sr.lens_version_id where lv.role_id=:r"),
        "results": q("select count(*) from result r join run_item ri on ri.id=r.run_item_id join stage_run sr "
                     "on sr.id=ri.stage_run_id join lens_version lv on lv.id=sr.lens_version_id where lv.role_id=:r"),
        "pairs": q("select count(*) from duplicate_pair where role_id=:r"),
    }


def test_reset_clears_the_position_but_keeps_people_and_files(session, user, role, monkeypatch):
    apps = populate(session, user, role, monkeypatch)
    before = counts(session, role)
    assert before["apps"] == 3 and before["results"] > 0 and before["pairs"] == 1
    assert len(ranking.ranking(session, user.id, role)["rows"]) == 2        # the merged-away copy is hidden

    cleared = reset_mod.reset(session, user.id, role)
    assert cleared["candidates"] == 3 and cleared["duplicate decisions"] == 1
    assert counts(session, role) == {"apps": 0, "runs": 0, "results": 0, "pairs": 0}
    assert ranking.ranking(session, user.id, role)["rows"] == []
    assert runner.progress(session, role)["state"] == "none"               # the old run no longer shows

    # people and their CVs survive, and the undone merge leaves nobody pointing at a merged record
    for app in apps:
        assert service_for("candidate", session).get(app.candidate_id) is not None
        assert service_for("candidate_version", session).latest(app.candidate_id).merged_into is None
    assert session.execute(text("select count(*) from document_version dv join document d on d.id=dv.document_id "
                                "where d.candidate_id = any(:c)"), {"c": [a.candidate_id for a in apps]}).scalar() == 3

    audit = service_for("audit_event", session).list(entity="position", entity_id=role)
    assert [a.action for a in audit] == ["reset"] and audit[0].detail["candidates"] == 3

    batch = service_for("source_batch", session).list(role_id=role)
    assert {b.state for b in batch} == {"reset"}


def test_work_can_start_again_after_a_reset(session, user, role, monkeypatch):
    populate(session, user, role, monkeypatch)
    reset_mod.reset(session, user.id, role)
    batch = service_for("source_batch", session, user.id).create(role_id=role, folder_link="x", total_files=1)
    app, how = read_one(session, user.id, role, batch.id, SourceFile("c0.pdf", "c0.pdf", 1),
                        JANE)
    assert how == "known" and app.status == "new"                           # same bytes: person reused, fresh application
    assert counts(session, role)["apps"] == 1


def test_reset_refuses_while_running(session, user, role, monkeypatch):
    class Alive:
        def done(self):
            return False
    monkeypatch.setitem(runner._active, str(role), Alive())
    with pytest.raises(runner.IntakeError, match="Pause"):
        reset_mod.reset(session, user.id, role)


def test_pause_needs_a_running_job_and_stops_new_work(session, user, role, tmp_path, monkeypatch):
    with pytest.raises(runner.IntakeError, match="Nothing is running"):
        runner.pause(session, user.id, role)

    (tmp_path / "a.pdf").write_bytes(make_pdf(BASE))
    src, stop = LocalSource(tmp_path), threading.Event()
    before = counts(session, role)
    stop.set()                                                              # paused before the CV was picked up
    assert runner._read_file(src, user.id, role, None, {}, src.walk("")[0], stop) is None
    assert counts(session, role) == before                                  # nothing read, nothing written

    class Alive:
        def done(self):
            return False
    monkeypatch.setitem(runner._active, str(role), Alive())
    monkeypatch.setitem(runner._stop, str(role), threading.Event())
    assert runner.progress(session, role)["state"] == "none"                # no batch yet
    batch = service_for("source_batch", session, user.id).create(role_id=role, folder_link="x", total_files=1)
    assert runner.progress(session, role)["state"] == "running"
    runner.pause(session, user.id, role)
    assert runner.progress(session, role)["state"] == "pausing"
    monkeypatch.setitem(runner._active, str(role), type("Done", (), {"done": lambda self: True})())
    service_for("source_batch", session, user.id).update(batch.id, state="paused")
    assert runner.progress(session, role)["state"] == "paused"


def test_every_upload_is_stamped_with_who_and_when(session, user, role):
    s = service_for("source_batch", session, user.id)
    a = s.create(role_id=role, folder_link="/cvs/one", total_files=3, created_by=user.id)
    b = s.create(role_id=role, folder_link="/cvs/two", total_files=5, created_by=user.id)
    ups = runner.uploads(session, role)
    assert {u["address"] for u in ups} == {"/cvs/one", "/cvs/two"}
    assert all(u["by"] == {"id": str(user.id), "name": user.name} and u["at"] is not None for u in ups)
    assert {u["id"] for u in ups} == {str(a.id), str(b.id)}
    assert ups[0]["at"] >= ups[1]["at"]                                       # newest first


def test_pause_is_audited_with_the_user(session, user, role, monkeypatch):
    class Alive:
        def done(self):
            return False
    monkeypatch.setitem(runner._active, str(role), Alive())
    monkeypatch.setitem(runner._stop, str(role), threading.Event())
    runner.pause(session, user.id, role)
    (event,) = service_for("audit_event", session).list(entity="position", entity_id=role, action="pause")
    assert event.user_id == user.id and event.at is not None


def test_bulk_passes_read_everything_first_then_details_then_check(monkeypatch):
    from unittest.mock import MagicMock

    from sieve.intake.source import SourceFile
    order = []
    files = [SourceFile(f"{n}.pdf", f"{n}.pdf", 1) for n in ("a", "b", "b-copy", "c")]
    same = {"a": "app-a", "b": "app-b", "b-copy": "app-b", "c": "app-c"}           # an identical copy resolves to the same candidate
    monkeypatch.setattr(runner, "_read_file", lambda src, actor, role, batch, runs, f, stop: order.append(("read", f.ref)) or same[f.ref[:-4]])
    monkeypatch.setattr(runner, "_model_step", lambda actor, lens, runs, stage, app, name, stop: order.append((stage, app)))
    monkeypatch.setattr(runner, "Session", lambda engine: MagicMock())
    monkeypatch.setattr(runner, "service_for", lambda *a, **k: MagicMock())
    monkeypatch.setattr(runner, "detect", lambda *a, **k: 0)
    monkeypatch.setattr(runner, "rank_role", lambda *a, **k: {})
    monkeypatch.setattr(runner, "_readers", lambda: type("Inline", (), {"map": staticmethod(map)})())
    monkeypatch.setattr(runner, "_workers", lambda: type("Inline", (), {"map": staticmethod(map)})())

    runner._run_batch(None, "u", "r", "l", "b", {"read": 1, "details": 2, "check": 3}, files, threading.Event())
    kinds = [k for k, _ in order]
    assert kinds == ["read"] * 4 + ["details"] * 3 + ["check"] * 3                 # all reads, then all details, then all checks
    assert [a for k, a in order if k == "details"] == ["app-a", "app-b", "app-c"]  # the copy did not cost a second model run

    order.clear()
    stop = threading.Event()
    monkeypatch.setattr(runner, "_read_file", lambda src, actor, role, batch, runs, f, st: (order.append(("read", f.ref)), st.set(), same[f.ref[:-4]])[2])
    runner._run_batch(None, "u", "r", "l", "b", {"read": 1, "details": 2, "check": 3}, files, stop)
    assert all(k == "read" for k, _ in order) and "details" not in [k for k, _ in order]      # paused after reading: no model passes
