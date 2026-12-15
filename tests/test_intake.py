import pymupdf
import pytest

from sieve.intake import check, extract, runner
from sieve.intake.read import identity, read_one
from sieve.intake.source import LocalSource, SourceError, SourceFile, files_of
from sieve.positions.service import PositionService
from sieve.services import service_for

JD = "Cloud Security Engineer. Secure AWS and Azure workloads. 5+ years, security cert preferred."
CV = ("Jane Doe\njane@example.com\nSecurity engineer. I have 7 years of experience in cloud security, "
      "mostly on AWS, and I enjoy threat modelling.")


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontsize=11)
    return doc.tobytes()


def test_local_source_lists_pdfs_and_blocks_traversal(tmp_path):
    (tmp_path / "a.pdf").write_bytes(make_pdf(CV))
    (tmp_path / "scores.xlsx").write_text("x")
    (tmp_path / "sub").mkdir()
    src = LocalSource(tmp_path)
    assert [f.name for f in files_of(src, "")] == ["a.pdf"]
    assert src.read(files_of(src, "")[0]).startswith(b"%PDF")
    assert {f["path"]: f["files"] for f in src.folders()} == {"": 1, "sub": 0}
    with pytest.raises(SourceError):
        src.walk("../..")


def test_identity_heuristic():
    assert identity(CV) == ("Jane Doe", "jane@example.com")


@pytest.fixture
def frozen(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Intake test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "t_years", "name": "Years", "description": "Total years",
                             "type": "number", "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    return rid


def test_read_extract_check_and_candidates_view(session, user, frozen, monkeypatch):
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=frozen, folder_link="", total_files=1)
    f, data = SourceFile("jane.pdf", "jane.pdf", 1), make_pdf(CV)

    app, how = read_one(session, user.id, frozen, batch.id, f, data)
    app2, how2 = read_one(session, user.id, frozen, batch.id, f, data)
    assert (how, how2, app2.id) == ("read", "known", app.id)       # same bytes are never re-read

    lens = s("lens_version").get(s("role").get(frozen).current_lens_id)
    groups = extract.lens_groups(session, user.id, lens)
    run = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running").id

    good = {"Years": {"value": 7, "quote": "7 years of experience"}}
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: good)
    assert extract.extract_application(session, user.id, run, lens, groups, app) == "done"
    rerun = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running").id
    assert extract.extract_application(session, user.id, rerun, lens, groups, app) == "skipped"  # next run

    chk = s("stage_run").create(lens_version_id=lens.id, stage="check", state="running").id
    monkeypatch.setattr(check, "complete_json",
                        lambda *a, **k: {"Years": {"supported": False, "reason": "quote says 7, not 8"}})
    assert check.check_application(session, user.id, chk, lens, app) == "flagged"

    out = runner.candidates(session, user.id, frozen)
    (row,), (col,) = out["rows"], out["columns"]
    assert row["name"] == "Jane Doe" and row["email"] == "jane@example.com"
    assert row["values"][col["id"]] == {"value": 7, "quote": "7 years of experience"}
    assert "quote says 7" in row["issues"][col["id"]][0]
    assert row["status"] == {"details": "done", "check": "flagged"}


def test_hallucinated_quote_is_flagged_not_stored(session, user, frozen, monkeypatch):
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=frozen, folder_link="", total_files=1)
    app, _ = read_one(session, user.id, frozen, batch.id, SourceFile("j.pdf", "j.pdf", 1), make_pdf(CV))
    lens = s("lens_version").get(s("role").get(frozen).current_lens_id)
    run = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running").id
    monkeypatch.setattr(extract, "complete_json",
                        lambda *a, **k: {"Years": {"value": 9, "quote": "nine years at Google"}})
    assert extract.extract_application(session, user.id, run, lens,
                                       extract.lens_groups(session, user.id, lens), app) == "flagged"
    (row,) = runner.candidates(session, user.id, frozen)["rows"]
    assert row["values"] == {} and len(row["issues"]) == 1


def test_start_requires_frozen_lens(session, user):
    rid = PositionService(session, user.id).create("Draft only", JD)["role"]["id"]
    with pytest.raises(runner.IntakeError, match="Freeze"):
        runner.start(session, user.id, rid, "")


def test_identity_is_refined_only_from_values_that_look_right():
    from sieve.intake.extract import refined_identity
    got = refined_identity({"full name": "  Asha   Rao ", "email": "asha@x.io", "phone": "+91 98765 43210"})
    assert got == {"name": "Asha Rao", "email": "asha@x.io", "phone": "+91 98765 43210"}
    assert refined_identity({"full name": "+91-7720047001 | manoj@gmail.com", "email": "not an email", "phone": "12"}) == {}
    assert refined_identity({"full name": "Senior Information Security Manager and Cloud Architect at a Large Bank"}) == {}
