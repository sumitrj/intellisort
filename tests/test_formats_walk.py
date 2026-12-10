import io

import docx
import pytest

from sieve.intake import extract, formats, source
from sieve.intake.formats import UnsupportedFile, listing_kind, sniff, to_markdown
from sieve.intake.source import LocalSource, describe, files_of, skipped_of
from tests.test_intake import CV, make_pdf


def make_docx(text: str) -> bytes:
    d = docx.Document()
    for line in text.splitlines():
        d.add_paragraph(line)
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Skill", "Splunk"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_listing_kind_by_name():
    assert listing_kind("cv.PDF") == listing_kind("cv.docx") == "readable"
    assert listing_kind("SANKAR.S") == listing_kind("Dilip.B.S") == listing_kind("resume") == "unknown"
    for n in ("scores.xlsx", "old.doc", "~$cv.docx", ".DS_Store", "data.csv"):
        assert listing_kind(n) == "ignored"


def test_sniff_trusts_bytes_not_names():
    assert sniff(make_pdf(CV)) == "pdf" and sniff(make_docx(CV)) == "docx"
    assert sniff(b"\x89PNG\r\n\x1a\n....") == "image" and sniff(b"Jane Doe\nSecurity engineer") == "text"
    assert sniff(b"PK\x03\x04 not really a zip") is None and sniff(bytes(range(256)) * 8) is None


def test_to_markdown_dispatches_on_content():
    text, how = to_markdown("SANKAR.S", make_pdf(CV))            # a PDF with no .pdf extension
    assert "Jane Doe" in text and how == "text"
    text, how = to_markdown("cv.docx", make_docx("Asha Rao\nCloud security, AWS"))
    assert "Asha Rao" in text and "Splunk" in text and how == "text"   # paragraphs and table cells
    assert to_markdown("notes.txt", b"Plain CV text, long enough to count.")[0].startswith("Plain CV")
    with pytest.raises(UnsupportedFile, match="not a readable CV"):
        to_markdown("scores.bin", bytes(range(256)) * 8)


def test_images_and_scans_go_to_ocr(monkeypatch):
    monkeypatch.setattr(formats, "_ocr", lambda name, data: "OCR TEXT")
    assert to_markdown("scan.png", b"\x89PNG\r\n\x1a\n....") == ("OCR TEXT", "ocr")
    assert to_markdown("blank.pdf", make_pdf("x")) == ("OCR TEXT", "ocr")      # no usable text layer


@pytest.fixture
def tree(tmp_path):
    for rel, data in {
        "Batch 1/a.pdf": make_pdf(CV), "Batch 1/Shortlisted/b.pdf": make_pdf(CV + " b"),
        "Batch 2/Selected/Deep/c.PDF": make_pdf(CV + " c"), "Batch 2/SANKAR.S": make_pdf(CV + " d"),
        "Batch 2/Scores.xlsx": b"PK", "Batch 2/old.doc": b"x", "Batch 2/.hidden/z.pdf": make_pdf(CV),
        "Batch 2/~$lock.docx": b"x", "top.docx": make_docx(CV),
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    return tmp_path


def test_walk_is_recursive_stable_and_skips_noise(tree):
    src = LocalSource(tree)
    names = [f.ref for f in files_of(src, "")]
    assert names == ["Batch 1/a.pdf", "Batch 1/Shortlisted/b.pdf", "Batch 2/SANKAR.S",
                     "Batch 2/Selected/Deep/c.PDF", "top.docx"]
    assert names == [f.ref for f in files_of(src, "")]                   # same order every time
    assert [f.ref for f in files_of(src, "Batch 1")] == ["Batch 1/a.pdf", "Batch 1/Shortlisted/b.pdf"]
    assert skipped_of(src, "") == {".xlsx": 1, ".doc": 1}                # reported, not silently dropped
    assert src.read(files_of(src, "")[2]).startswith(b"%PDF")


def test_describe_counts_folders_and_skips(tree, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(source, "get_settings", lambda: SimpleNamespace(source_root=str(tree), source_host_dir=""))
    d = describe("")
    assert d["ok"] and d["files"] == 5 and d["folders"] == 5 and d["skipped"] == {".xlsx": 1, ".doc": 1}


def test_symlink_out_of_the_mount_is_not_followed(tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.pdf").write_bytes(make_pdf("secret"))
    (tree / "link").symlink_to(outside)
    assert all("secret" not in f.name for f in LocalSource(tree).walk(""))


def test_long_cvs_are_cut_in_the_middle_and_say_so(monkeypatch):
    class Cfg:
        llm_max_cv_chars = 1000
    monkeypatch.setattr(extract, "get_settings", lambda: Cfg)
    long = "START " + "x" * 3000 + " END"
    cut, was = extract.fit_to_context(long)
    assert was and len(cut) < 1100 and cut.startswith("START") and cut.endswith("END") and "omitted" in cut
    assert extract.fit_to_context("short") == ("short", False)
