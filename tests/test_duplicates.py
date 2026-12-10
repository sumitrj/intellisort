import pytest

from sieve.intake import duplicates, runner
from sieve.intake.duplicates import DuplicateError, _name_tokens, _stem, _words, compare
from sieve.intake.read import phone_of, read_one
from sieve.intake.source import SourceFile
from sieve.positions.service import PositionService
from sieve.services import service_for
from tests.test_intake import JD, make_pdf

BASE = "Security engineer with seven years of experience in cloud security, threat modelling and incident response."


def feat(name, email=None, phone=None, file="a.pdf", body=BASE):
    return {"name": name, "email": email, "phone": phone, "file": file, "name_tokens": _name_tokens(name),
            "stem": _stem(file), "words": _words(body)}


def test_phone_normalised():
    assert phone_of("call +91 98450 11122 today") == "9845011122"
    assert phone_of("no number, year 2021-2024") is None


def test_file_name_stems():
    assert _stem("meera_iyer_v2.pdf") == _stem("Meera Iyer (1).pdf") == _stem("data/meera_iyer.pdf") == "meeraiyer"
    assert _stem("cv_1656.pdf") == ""   # too generic to compare


def test_compare_rules():
    assert compare(feat("A B", email="a@x.io"), feat("Other", email="a@x.io"))[0] == "likely"
    assert compare(feat("A B", phone="9845011122"), feat("C D", phone="9845011122"))[0] == "likely"
    assert compare(feat("Asha Rao", file="asha_rao.pdf", body="alpha beta"),
                   feat("Asha K Rao", file="asha_rao (1).pdf", body="gamma delta"))[0] == "possible"
    assert compare(feat("Asha Rao", file="x.pdf", body="a b c"), feat("Asha Rao", file="y.pdf", body="d e f")) is None  # namesakes
    assert compare(feat("Asha Rao", body="alpha beta"), feat("Meera Iyer", body="gamma delta")) is None


@pytest.fixture
def pool(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Dup test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "t_years", "name": "Years", "description": "d", "type": "number",
                             "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=rid, folder_link="", total_files=3)

    def add(file, text):
        app, _ = read_one(session, user.id, rid, batch.id, SourceFile(file, file, 1), make_pdf(text))
        return app

    a = add("jane.pdf", f"Jane Doe\njane@example.com\n+91 98450 11122\n{BASE}")
    b = add("jane_resaved (1).pdf", f"J. Doe\njane@example.com\n{BASE} Updated.")      # same email
    c = add("meera.pdf", "Meera Iyer\nmeera@example.com\nPrincipal architect with twelve years in zero trust design.")
    return rid, a, b, c


def test_detect_merge_undo_roundtrip(session, user, pool):
    rid, a, b, _c = pool
    assert duplicates.detect(session, user.id, rid) == 1
    assert duplicates.detect(session, user.id, rid) == 0                      # idempotent
    (pair,) = duplicates.listing(session, user.id, rid)["open"]
    assert pair["confidence"] == "likely" and "Same email address" in pair["reasons"]
    assert len(runner.candidates(session, user.id, rid)["rows"]) == 3

    keep = str(a.candidate_id)
    with pytest.raises(DuplicateError):
        duplicates.merge(session, user.id, pair["id"], "not-a-candidate")
    duplicates.merge(session, user.id, pair["id"], keep)
    rows = runner.candidates(session, user.id, rid)["rows"]
    assert len(rows) == 2 and any(r["also_files"] == ["jane_resaved (1).pdf"] for r in rows)
    assert service_for("application", session).get(b.id).status == "duplicate"
    with pytest.raises(DuplicateError):
        duplicates.merge(session, user.id, pair["id"], keep)                   # already decided

    duplicates.undo(session, user.id, pair["id"])
    assert len(runner.candidates(session, user.id, rid)["rows"]) == 3
    assert service_for("application", session).get(b.id).status == "new"
    assert service_for("candidate_version", session).latest(b.candidate_id).merged_into is None


def test_keep_separate_survives_rescans(session, user, pool):
    rid, *_ = pool
    duplicates.detect(session, user.id, rid)
    (pair,) = duplicates.listing(session, user.id, rid)["open"]
    duplicates.separate(session, user.id, pair["id"])
    assert duplicates.detect(session, user.id, rid) == 0
    assert duplicates.listing(session, user.id, rid) == {"open": [], "merged": []}


def test_triangle_does_not_ask_about_merged_away_candidate(session, user, pool):
    rid, a, _b, _c = pool
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=rid, folder_link="", total_files=1)
    third, _ = read_one(session, user.id, rid, batch.id, SourceFile("jd3.pdf", "jd3.pdf", 1),
                        make_pdf(f"J Doe\njane@example.com\n{BASE} Third copy."))
    duplicates.detect(session, user.id, rid)
    assert len(duplicates.listing(session, user.id, rid)["open"]) == 3
    first = next(p for p in duplicates.listing(session, user.id, rid)["open"]
                 if {p["a"]["file"], p["b"]["file"]} == {"jane.pdf", "jane_resaved (1).pdf"})
    duplicates.merge(session, user.id, first["id"], str(a.candidate_id))
    left = duplicates.listing(session, user.id, rid)["open"]
    assert len(left) == 1 and {left[0]["a"]["file"], left[0]["b"]["file"]} == {"jane.pdf", "jd3.pdf"}
    assert third is not None
