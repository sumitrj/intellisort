from types import SimpleNamespace

import pytest

from sieve.intake import source
from sieve.intake.source import SourceError, describe, files_of, resolve
from tests.test_intake import CV, make_pdf


@pytest.fixture
def cvs(tmp_path, monkeypatch):
    (tmp_path / "pool").mkdir()
    (tmp_path / "pool" / "a.pdf").write_bytes(make_pdf(CV))
    (tmp_path / "pool" / "b.pdf").write_bytes(make_pdf(CV + " more"))
    (tmp_path / "top.pdf").write_bytes(make_pdf(CV))
    monkeypatch.setattr(source, "get_settings",
                        lambda: SimpleNamespace(source_root=str(tmp_path), source_host_dir="/host/cvs"))
    return tmp_path


@pytest.mark.parametrize("pasted", ["pool", "pool/", "/host/cvs/pool", "/host/cvs/pool/", '"/host/cvs/pool"',
                                    "  /host/cvs/pool  ", "file:///host/cvs/pool"])
def test_local_addresses_resolve_to_the_same_folder(cvs, pasted):
    src, folder, kind = resolve(pasted)
    assert (kind, folder) == ("local", "pool") and len(files_of(src, folder)) == 2


def test_container_path_and_top_folder(cvs):
    assert resolve(f"{cvs}/pool")[1] == "pool"
    assert resolve("")[1] == "" and resolve("/host/cvs")[1] == "" and resolve("/host/cvs/")[1] == ""


def test_paths_outside_the_mount_are_refused_with_a_way_forward(cvs):
    for bad in ("/etc", "/host/cvs/../../etc", "~/Documents", "C:\\Users\\me\\cvs", "/host/cvs2/pool"):
        with pytest.raises(SourceError) as e:
            src, folder, _ = resolve(bad)
            src.walk(folder)
        assert "CV" in str(e.value)
    assert "CV_SOURCE_DIR" in describe("/etc")["error"]


def test_single_pdf_path(cvs):
    d = describe("/host/cvs/pool/a.pdf")
    assert d["ok"] and d["files"] == 1 and d["sample"] == ["a.pdf"]


def test_describe_reports_files_or_problems_without_raising(cvs):
    assert describe("pool") == {"ok": True, "kind": "local", "folder": "pool", "files": 2, "folders": 1,
                                "skipped": {}, "sample": ["a.pdf", "b.pdf"], "error": None}
    assert describe("")["files"] == 3 and describe("")["folders"] == 2     # the walk goes into subfolders
    assert describe("nope")["ok"] is False and "not found" in describe("nope")["error"]
    (cvs / "empty").mkdir()
    assert "No readable CV" in describe("empty")["error"]


@pytest.mark.parametrize("link", ["https://contoso-my.sharepoint.com/:f:/g/personal/hr/EabC", "https://1drv.ms/f/s!Abc",
                                  "https://onedrive.live.com/?id=1", "onedrive:/Recruiting/CVs"])
def test_onedrive_addresses_are_recognised_but_not_connected_yet(cvs, link):
    assert resolve(link)[2] == "onedrive"
    d = describe(link)
    assert d["ok"] is False and "OneDrive is not connected" in d["error"]


def test_other_links_are_not_onedrive(cvs):
    assert "not a OneDrive" in describe("https://example.com/cvs")["error"]
