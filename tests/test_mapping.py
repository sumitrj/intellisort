import numpy as np
import pytest

from sieve.intake.read import read_one
from sieve.intake.source import SourceFile
from sieve.mapping import pipeline, service
from sieve.positions.service import PositionService
from sieve.services import service_for
from tests.test_intake import JD, make_pdf

CLOUD = "cloud security engineer AWS Azure Terraform IAM guardrails CSPM KMS encryption landing zones"
SOC = "SOC analyst Splunk SIEM triage incident response MITRE ATT&CK threat hunting EDR alerts detection"
DATA = "data engineer Spark Databricks Airflow Kafka pipelines Delta Lake warehouse dbt streaming batch"


def docs(theme, n, seed):
    rnd = np.random.default_rng(seed)
    words = theme.split()
    return [" ".join(rnd.choice(words, size=40)) + f" person{seed}{i}" for i in range(n)]


def test_clusters_follow_themes_and_layout_is_bounded():
    texts = docs(CLOUD, 6, 1) + docs(SOC, 6, 2) + docs(DATA, 6, 3)
    res = pipeline.build_map(texts)
    assert len(set(res.labels)) == 3
    for theme in range(3):                               # each theme lands wholly in one group
        assert len(set(res.labels[theme * 6:(theme + 1) * 6])) == 1
    assert res.xyz.min() >= 0 and res.xyz.max() <= 1 and res.xyz.shape == (18, 3)
    soc_group = int(res.labels[6])
    assert {"splunk", "siem"} & set(res.terms[soc_group])    # the terms say what sets the group apart


def test_deterministic_and_small_pools():
    texts = docs(CLOUD, 4, 1) + docs(SOC, 4, 2)
    assert (pipeline.build_map(texts).labels == pipeline.build_map(texts).labels).all()
    assert len(set(pipeline.build_map(docs(CLOUD, 3, 1)).labels)) == 1       # too small to split
    with pytest.raises(pipeline.MapError, match="at least 3"):
        pipeline.build_map(docs(CLOUD, 2, 1))


@pytest.fixture
def pool(session, user):
    ps = PositionService(session, user.id)
    rid = ps.create("Map test", JD)["role"]["id"]
    ps.set_parameters(rid, [{"key": "years_experience", "name": "Years", "description": "d", "type": "number",
                             "extraction_hint": None}])
    ps.set_prompt(rid, "Write a warm email to {name}.")
    ps.freeze(rid)
    batch = service_for("source_batch", session, user.id).create(role_id=rid, folder_link="", total_files=0)

    def add(i, theme):
        read_one(session, user.id, rid, batch.id, SourceFile(f"c{i}.pdf", f"c{i}.pdf", 1),
                 make_pdf(f"Person {i}\nperson{i}@x.io\n" + theme + f" extra{i}"))
    for i, t in enumerate([CLOUD] * 3 + [SOC] * 3):
        add(i, t)
    return rid, add


def test_build_view_rename_and_staleness(session, user, pool, monkeypatch):
    rid, add = pool
    monkeypatch.setattr(service, "complete_json",
                        lambda system, prompt, *a, **k: {"label": "Cloud people" if "AWS" in prompt else "SOC people",
                                                         "description": "Shared background."})
    assert service.view(session, user.id, rid)["state"] == "none"
    out = service.build(session, user.id, rid)
    assert out == {"built": True, "clusters": 2, "candidates": 6}
    assert service.build(session, user.id, rid)["built"] is False               # same pool: nothing to do

    v = service.view(session, user.id, rid)
    assert v["state"] == "ready" and len(v["points"]) == 6 and {c["size"] for c in v["clusters"]} == {3}
    assert {c["label"] for c in v["clusters"]} == {"Cloud people", "SOC people"}
    assert all(0 <= p["x"] <= 1 and 0 <= p["z"] <= 1 and p["tier"] == "unranked" for p in v["points"])

    service.rename(session, user.id, v["clusters"][0]["id"], "  Blue team  ")
    assert "Blue team" in {c["label"] for c in service.view(session, user.id, rid)["clusters"]}
    with pytest.raises(pipeline.MapError):
        service.rename(session, user.id, v["clusters"][0]["id"], "   ")

    add(9, DATA)                                                               # pool changed
    assert service.view(session, user.id, rid)["state"] == "stale"
    assert service.build(session, user.id, rid)["built"] is True


def test_model_failure_falls_back_to_terms(session, user, pool, monkeypatch):
    rid, _ = pool

    def boom(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(service, "complete_json", boom)
    service.build(session, user.id, rid)
    labels = [c["label"] for c in service.view(session, user.id, rid)["clusters"]]
    assert len(labels) == 2 and all(label and label != "Group" for label in labels)


def test_names_are_not_vocabulary():
    texts = [f"Asha Rao cloud security AWS guardrails IAM {i}" for i in range(4)] + \
            [f"Meera Iyer splunk siem triage detection {i}" for i in range(4)]
    res = pipeline.build_map(texts, frozenset({"asha", "rao", "meera", "iyer"}))
    assert not ({"asha", "rao", "meera", "iyer"} & {t for ts in res.terms.values() for t in ts})


def test_group_names_are_unique(session, user, pool, monkeypatch):
    rid, _ = pool
    monkeypatch.setattr(service, "complete_json", lambda *a, **k: {"label": "Security people", "description": "x"})
    service.build(session, user.id, rid)
    labels = [c["label"] for c in service.view(session, user.id, rid)["clusters"]]
    assert len(labels) == len(set(labels)) == 2
