"""The MCP tools over a fake Sieve API: filters, joins, funnel, aggregates, comparisons. No database, no model."""
import json

import httpx
import pytest

from sieve.mcp_server import logic
from sieve.mcp_server.data import Api, DataError, Store

CATS = ["Security Leadership", "Technical Domain Expertise"]
NAMES = ["Asha Rao", "Ben Cole", "Chen Wu", "Dev Patel", "Eli Ross", "Fay Lim", "Gus Hart", "Hana Ito"]


def fake_api():
    cols = [{"id": f"col-{k}", "key": k, "name": k, "type": "text"} for k in ("years_experience", "current_title", "current_employer", "certifications", "skills", "location", "education")]
    rows, ranks, points, res_rows = [], [], [], []
    for i, n in enumerate(NAMES):
        v = {"col-years_experience": {"value": 5 + 2 * i, "quote": "q"}, "col-current_title": {"value": "Security Lead" if i % 2 else "Analyst", "quote": "q"},
             "col-current_employer": {"value": f"Corp{i % 3}", "quote": "q"}, "col-certifications": {"value": ["CISSP, CISM"] if i < 4 else ["CEH"], "quote": "q"},
             "col-skills": {"value": ["SIEM", "Cloud"], "quote": "q"}, "col-location": {"value": "Pune, India" if i % 2 else "Delhi, India", "quote": "q"},
             "col-education": {"value": ["MBA, IIM"] if i == 0 else [], "quote": "q"}}
        rows.append({"application_id": f"id{i}", "name": n, "email": f"{n.split()[0].lower()}@x.io", "file": f"{n}.pdf", "status": {"details": "done", "check": "done"}, "values": v, "issues": {}, "notes": [], "also_files": []})
        ranks.append({"application_id": f"id{i}", "rank": i + 1, "tier": "strong" if i < 5 else "possible", "score": 1})
        points.append({"application_id": f"id{i}", "name": n, "x": i / 10, "y": (i % 3) / 3, "z": 0.1, "cluster_id": "c1" if i < 4 else "c2"})
        res_rows.append({"place": i + 1, "application_id": f"id{i}", "name": n, "grade": "A+" if i == 0 else "A" if i < 3 else "C", "result": "Champion" if i == 0 else f"Out in stage {max(1, 4 - i // 2)}",
                         "wins": max(0, 3 - i // 2), "losses": 0 if i == 0 else 1, "duels": 3, "rating": 1700 - 20 * i, "rating_lo": 1650 - 20 * i, "rating_hi": 1750 - 20 * i,
                         "exit_stage": None if i == 0 else max(1, 4 - i // 2), "profile": {"Security Leadership": 9 - i * 0.5, "Technical Domain Expertise": 5 + i * 0.4}})
    results = {"tournament": {"id": "t1", "name": "Big run", "kind": "competition", "criteria": "Prefer proven security leaders.", "status": "done", "winner": "id0",
                              "entrants": [{"application_id": f"id{i}", "name": n} for i, n in enumerate(NAMES)]},
               "rows": res_rows, "duel_count": 7, "categories": [{"name": c, "weight": 3} for c in CATS], "met": [["id0", "id1"], ["id0", "id2"]], "grades": [{"grade": "A+", "meaning": "Champion"}]}
    csv_text = "﻿stage,label,candidate_a,candidate_b,a_score,b_score,margin,winner,summary\n1,Stage 1,Asha Rao,Ben Cole,9,5,4,Asha Rao,Candidate A wins.\n"

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        table = {
            "/positions": [{"id": "p1", "title": "Security Manager", "created_at": "2026-12-10"}],
            "/positions/p1/candidates": {"columns": cols, "rows": rows}, "/positions/p1/ranking": {"rows": ranks},
            "/positions/p1/map": {"points": points, "clusters": [{"id": "c1", "label": "Leaders", "size": 4, "terms": ["grc"]}, {"id": "c2", "label": "Engineers", "size": 4, "terms": ["soc"]}]},
            "/positions/p1/tournaments": [{"id": "t1", "name": "Big run", "status": "done", "at": "2026-12-14", "entrants": 8, "played": 7, "kind": "competition"},
                                          {"id": "t2", "name": "Head to head: a vs b", "status": "done", "at": "2026-12-15", "entrants": 2, "played": 1, "kind": "compare"}],
            "/tournaments/t1/results": results, "/positions/p1/intake": {"total": 10, "steps": {"read": {"done": 8, "flagged": 0, "failed": 0}, "details": {"done": 6, "flagged": 2, "failed": 0}, "check": {"done": 7, "flagged": 1, "failed": 0}}},
            "/positions/p1/duplicates": {"open": [], "merged": [{"id": "d"}]}, "/tournaments/t1/sanity": [{"check": "x", "ok": True, "detail": "d"}],
            "/tournaments/t1/headtohead": {"a": {"id": "id0", "name": "Asha Rao"}, "b": {"id": "id1", "name": "Ben Cole"}, "kind": "direct", "can_play": False, "verdict": "Asha won 9 to 5.",
                                           "model": {"rating_gap": 20, "p_a_beats_b": 0.53}, "duels": [{"a_total": 9, "b_total": 5, "categories": [{"category": "Security Leadership", "weight": 3, "a": 9, "b": 5}],
                                                                                                         "biggest_swing": "Security Leadership", "turns": [{"speaker": "judge", "category": "Security Leadership", "text": "A has the edge", "quotes_verified": 1, "quotes_total": 1}]}]},
        }
        if path == "/tournaments/t1/export":
            return httpx.Response(200, text=csv_text)
        if path in table:
            return httpx.Response(200, json=table[path])
        return httpx.Response(404, json={"detail": f"no {path}"})
    return Api("http://fake", httpx.MockTransport(handler))


@pytest.fixture
def store():
    return Store(fake_api())


@pytest.fixture
def snap(store):
    return store.snapshot()


def test_the_join_uses_the_real_tournament_and_ignores_two_person_head_to_heads(snap):
    assert snap.tournament["id"] == "t1" and len(snap.rows) == 8
    a = snap.by_id["id0"]
    assert a["certifications"] == ["CISSP", "CISM"] and a["place"] == 1 and a["cluster"] == "Leaders" and a["years"] == 5 and a["signature"]       # one comma-joined string is split


def test_search_filters_combine_and_resolve_names(store, snap):
    got = logic.search(snap, certification="cissp", min_years=7, limit=10, sort="years")
    assert [c["name"] for c in got["candidates"]] == ["Dev Patel", "Chen Wu", "Ben Cole"] and got["matched"] == 3
    assert logic.search(snap, scores="Security Leadership>=8.5")["matched"] == 2
    assert logic.search(snap, query="pune security")["matched"] == 4 and logic.search(snap, top=2)["matched"] == 2
    with pytest.raises(DataError, match="Categories"):
        logic.search(snap, scores="Nonsense>=3")
    assert logic.resolve(snap, "asha")["id"] == "id0"
    with pytest.raises(DataError, match="matches"):
        logic.resolve(snap, "a")


def test_candidate_record_includes_duels_by_id(store, snap):
    c = logic.candidate(store, snap, "Asha Rao")
    assert c["candidate"]["email"] == "asha@x.io" and c["duels"][0]["opponent"] == "Ben Cole" and c["duels"][0]["result"] == "won"


def test_funnel_counts_every_step_and_never_negative(snap):
    f = logic.funnel(snap)["funnel"]
    names = [x["stage"] for x in f]
    assert names[:2] == ["Files found", "Unique candidates read"] and names[-1] == "Champion" and f[-1]["count"] == 1
    assert f[0]["count"] == 10 and f[1]["count"] == 8 and all(x["pct_of_first"] is None or x["pct_of_first"] <= 100 for x in f)
    stage1 = next(x for x in f if x["stage"] == "Reached stage 1")
    assert stage1["count"] == 8


def test_aggregate_and_crosstab_group_multi_valued_facets(snap):
    a = logic.aggregate(snap, "certification", "count")
    by = {g["group"]: g for g in a["groups"]}
    assert by["CISSP"]["count"] == 4 and by["CEH"]["count"] == 4 and "avg_security_leadership" in by["CISSP"] and a["chart_svg"].startswith("<svg")
    assert logic.aggregate(snap, "years_band", "avg_rating", grade="A+,A")["candidates_considered"] == 3
    with pytest.raises(DataError):
        logic.aggregate(snap, "nonsense")
    x = logic.crosstab(snap, "cluster", "grade")
    assert sum(sum(v for k, v in row.items() if k != "row") for row in x["matrix"]) == 8


def test_compare_gives_reasons_for_pairs_and_a_radar(store, snap):
    out = logic.compare(store, snap, ["Asha Rao", "Ben Cole"])
    assert out["head_to_head"][0]["met"] and out["head_to_head"][0]["judge_reasons"][0]["category"] == "Security Leadership" and out["chart_svg"].startswith("<svg")
    assert out["ranking_by_rating"] == ["Asha Rao", "Ben Cole"] and logic.compare(store, snap, ["Asha Rao", "Ben Cole"], reasons=False).get("head_to_head") is None
    with pytest.raises(DataError):
        logic.compare(store, snap, ["Asha Rao"])


def test_near_equal_lists_and_similarity_and_subgroups(snap):
    n = logic.near_equal(snap, rating_gap=25, profile_apart=3)
    assert n["lists"] and all(len(x["members"]) >= 2 for x in n["lists"]) and logic.near_equal(snap, rating_gap=1, profile_apart=0.01)["lists"] == []
    s = logic.similar(snap, "Asha Rao", 3)
    assert len(s["similar"]) == 3 and all(x["name"] != "Asha Rao" for x in s["similar"])
    assert sum(g["count"] for g in logic.subgroups(snap, 2)["subgroups"]) == 8


def test_the_server_wraps_tools_in_compact_json_and_reports_bad_input(monkeypatch, store):
    from sieve.mcp_server import server
    monkeypatch.setattr(server, "store", store)
    out = server.search_candidates(query="Asha")
    assert out.startswith("{") and ": " not in out[:40] and json.loads(out)["candidates"][0]["name"] == "Asha Rao"      # compact separators
    assert len(server.mcp._tool_manager.list_tools()) == 16
    with pytest.raises(DataError):
        server.get_candidate("zzz")
