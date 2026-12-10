import itertools
import random
from types import SimpleNamespace

import pymupdf
import pytest

from sieve.intake import extract
from sieve.intake.chunks import Found, merge, split_chunks
from sieve.intake.read import read_one
from sieve.intake.source import SourceFile
from sieve.positions.service import PositionService
from sieve.services import service_for
from tests.test_intake import JD


# ───────── splitting ─────────
def test_short_text_is_one_chunk():
    assert split_chunks("a\nb\nc", 100) == ["a\nb\nc"]


@pytest.mark.parametrize("seed", range(8))
def test_nothing_is_dropped_whatever_the_shape(seed):
    rnd = random.Random(seed)
    lines = ["".join(rnd.choice("abcde fgh") for _ in range(rnd.choice([3, 20, 80, 400, 1500]))) + f" #{i}"
             for i in range(60)]
    text, limit = "\n".join(lines), rnd.choice([300, 700, 1200])
    chunks = split_chunks(text, limit, 120)
    assert all(len(c) <= limit for c in chunks)
    joined = "".join(chunks)
    for i, ln in enumerate(lines):                       # every line, including the huge ones, survives somewhere
        tag = f"#{i}"
        assert tag in joined, f"line {i} was lost"
    assert sum(len(c) for c in chunks) >= len(text) - len(lines)   # nothing shorter than the original in total


def test_neighbouring_chunks_overlap_so_a_cut_never_splits_a_role():
    lines = [f"Line {i:03d} describing some work done in this role.\n" for i in range(80)]
    chunks = split_chunks("".join(lines), 600, 200)
    assert len(chunks) > 3
    for a, b in itertools.pairwise(chunks):
        assert a.splitlines()[-1] in b                     # the end of one chunk opens the next


def test_single_enormous_line_is_split_not_lost():
    text = "x" * 2500
    chunks = split_chunks(text, 1000, 100)
    assert all(len(c) <= 1000 for c in chunks) and "".join(chunks).count("x") >= 2500


# ───────── merging ─────────
def test_lists_are_the_union_of_every_chunk():
    got, evidence, note = merge("list", [Found(2, ["CISSP", "CCSP"], "Holds CISSP, CCSP"),
                                         Found(0, ["AWS Security", "cissp"], "AWS Security; CISSP")])
    assert got == ["AWS Security", "cissp", "CCSP"] and note is None          # CV order, case-insensitive dedupe
    assert evidence == "AWS Security; CISSP … Holds CISSP, CCSP"


def test_single_values_take_the_first_and_report_disagreement():
    got, quote, note = merge("number", [Found(3, 3, "3 years at Acme"), Found(0, 7, "7 years of experience")])
    assert (got, quote) == (7, "7 years of experience")
    assert note == "other values found elsewhere in the CV: 3"                # kept visible, not silently dropped
    assert merge("number", [Found(0, 7, "q"), Found(1, "7.0", "q2")])[2] is None   # same number, no noise
    assert merge("text", [Found(0, "Acme", "q"), Found(1, "ACME", "q2")])[2] is None


# ───────── a whole extraction over a long CV ─────────
def long_pdf(lines):
    doc = pymupdf.open()
    for i in range(0, len(lines), 30):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), "\n".join(lines[i:i + 30]), fontsize=10)
    return doc.tobytes()


FILL = [f"Routine duty number {i} handled with care and attention to detail." for i in range(1, 400)]
LINES = (["Asha Rao", "asha@x.io", "Senior engineer with 7 years of experience in security.",
          "Holds CERT-ALPHA certification."] + FILL[:30]
         + ["Administered Splunk for the whole SOC.", "Led the TOOL-MIDDLE rollout."] + FILL[30:60]
         + ["Holds CERT-BETA certification.", "Earlier role: 3 years of experience at Acme."])


def fake_model(calls):
    """Answers only from the text it is shown, like a real extractor: whatever is in this chunk, nothing else."""
    def complete_json(system, user, schema, name="out", max_tokens=0):
        calls.append(user)
        out = {}
        for key in schema["properties"]:
            hits = [ln for ln in user.splitlines() if (
                (key == "Years" and "years of experience" in ln) or
                (key == "Certifications" and "CERT-" in ln) or
                (key == "Tools" and ("Splunk" in ln or "TOOL-" in ln)))]
            if not hits:
                out[key] = {"value": None, "quote": None}
            elif key == "Years":
                out[key] = {"value": int(hits[0].split("with ")[-1].split(" ")[0] if "with " in hits[0] else
                                         hits[0].split(": ")[-1].split(" ")[0]), "quote": hits[0]}
            elif key == "Certifications":
                out[key] = {"value": [ln.split()[1] for ln in hits], "quote": hits[0]}
            else:
                out[key] = {"value": ["Splunk" if "Splunk" in ln else "TOOL-MIDDLE" for ln in hits], "quote": hits[0]}
        return out
    return complete_json


@pytest.fixture
def frozen(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Chunk test", JD)["role"]["id"]
    ps.set_parameters(rid, [
        {"key": "years", "name": "Years", "description": "d", "type": "number", "extraction_hint": None},
        {"key": "certs", "name": "Certifications", "description": "d", "type": "list", "extraction_hint": None},
        {"key": "tools", "name": "Tools", "description": "d", "type": "list", "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    return rid


def run_extraction(session, user, role, monkeypatch, limit):
    s = lambda t: service_for(t, session, user.id)
    batch = s("source_batch").create(role_id=role, folder_link="x", total_files=1)
    app, _ = read_one(session, user.id, role, batch.id, SourceFile("long.pdf", "long.pdf", 1), long_pdf(LINES))
    lens = s("lens_version").get(s("role").get(role).current_lens_id)
    run = s("stage_run").create(lens_version_id=lens.id, stage="details", state="running").id
    calls = []
    monkeypatch.setattr(extract, "complete_json", fake_model(calls))
    monkeypatch.setattr(extract, "get_settings", lambda: SimpleNamespace(llm_max_cv_chars=limit, chunk_overlap_chars=150))
    groups = extract.lens_groups(session, user.id, lens)
    state = extract.extract_application(session, user.id, run, lens, groups, app)
    item = next(i for i in s("run_item").list(application_id=app.id) if i.attempts > 0 and i.stage_run_id == run)
    results = {s("parameter_version").get(r.parameter_version_id).name: r for r in s("result").list(run_item_id=item.id)}
    flags = [f.reason for f in s("flag").list(run_item_id=item.id)]
    return state, calls, results, flags


def test_a_long_cv_is_read_in_full_and_details_from_every_part_are_kept(session, user, frozen, monkeypatch):
    state, calls, results, flags = run_extraction(session, user, frozen, monkeypatch, limit=900)
    assert len(calls) > 3                                              # read in several parts, one call each
    assert all("part " in c and " of " in c for c in calls)            # each call is told it is a part
    assert results["Certifications"].value == ["CERT-ALPHA", "CERT-BETA"]     # start AND end of the CV
    assert sorted(results["Tools"].value) == ["Splunk", "TOOL-MIDDLE"]         # the middle, which truncation lost
    assert results["Years"].value == 7                                          # first stated value wins
    assert any("other values found elsewhere in the CV: 3" in f for f in flags)  # the conflicting 3 is not hidden
    assert not any("long CV" in f or "omitted" in f for f in flags)             # nothing was skipped, nothing apologised for
    assert state == "flagged"


def test_a_short_cv_still_takes_one_call_per_group(session, user, frozen, monkeypatch):
    _state, calls, results, _flags = run_extraction(session, user, frozen, monkeypatch, limit=100000)
    assert len(calls) == 1 and "part " not in calls[0]                 # no chunking when it all fits
    assert results["Certifications"].value == ["CERT-ALPHA", "CERT-BETA"]
