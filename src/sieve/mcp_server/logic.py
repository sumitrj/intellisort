"""The questions a chatbot can ask, as plain functions over a Snapshot. Deterministic: filter, join, count, sort. No model."""
import csv
import io
import math
import re
from collections import Counter, defaultdict

from sieve.mcp_server import charts
from sieve.mcp_server.data import DataError, Snapshot, Store, short, slug

MAX_ROWS = 200


# ───────────────────────── filters shared by search, aggregates and charts ─────────────────────────
def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in re.split(r"[,;|]", v or "") if x.strip()]


def _blob(r: dict) -> str:
    return " ".join([r["name"], r["email"] or "", r["phone"], r["title"], r["employer"], r["location"], r["leadership"], r["file"], *r["previous_companies"],
                     *r["education"], *r["skills"], *r["certifications"], *r["frameworks"]]).lower()


def _score_rules(spec: str | None, cats: list[str]) -> list[tuple[str, str, float]]:
    out = []
    for part in _csv(spec):
        m = re.match(r"^(.+?)\s*(>=|<=|>|<)\s*([0-9.]+)$", part)
        if not m:
            raise DataError(f"Could not read the score rule '{part}'. Use e.g. 'Security Leadership>=8, Risk<6'. Categories: {', '.join(cats)}")
        name = next((c for c in cats if m.group(1).strip().lower() in c.lower()), None)
        if not name:
            raise DataError(f"No judged category matches '{m.group(1)}'. Categories: {', '.join(cats)}")
        out.append((name, m.group(2), float(m.group(3))))
    return out


def select(s: Snapshot, query: str | None = None, cluster: str | None = None, grade: str | None = None, fit_tier: str | None = None,
           certification: str | None = None, framework: str | None = None, skill: str | None = None, employer: str | None = None,
           previous_company: str | None = None, education: str | None = None, location: str | None = None, signature: str | None = None,
           min_years: float | None = None, max_years: float | None = None, top: int | None = None, scores: str | None = None) -> list[dict]:
    words = [w for w in (query or "").lower().split() if w]
    rules = _score_rules(scores, s.cat_names)
    any_of = lambda have, wants: not wants or any(w.lower() in h.lower() for w in wants for h in have)
    out = []
    for r in s.rows:
        if words and not all(w in _blob(r) for w in words):
            continue
        if cluster and cluster.lower() not in r["cluster"].lower():
            continue
        if grade and r["grade"] not in _csv(grade):
            continue
        if fit_tier and r["fit_tier"] not in [x.lower() for x in _csv(fit_tier)]:
            continue
        if signature and signature.lower() not in r["signature"].lower():
            continue
        if not (any_of(r["certifications"], _csv(certification)) and any_of(r["frameworks"], _csv(framework)) and any_of(r["skills"], _csv(skill))
                and any_of(r["previous_companies"], _csv(previous_company)) and any_of(r["education"], _csv(education))):
            continue
        if employer and employer.lower() not in r["employer"].lower():
            continue
        if location and location.lower() not in r["location"].lower():
            continue
        if min_years is not None and (r["years"] is None or r["years"] < min_years):
            continue
        if max_years is not None and (r["years"] is None or r["years"] > max_years):
            continue
        if top is not None and (r["place"] is None or r["place"] > top):
            continue
        if any(c not in r["profile"] or not {">=": r["profile"][c] >= v, "<=": r["profile"][c] <= v, ">": r["profile"][c] > v, "<": r["profile"][c] < v}[op] for c, op, v in rules):
            continue
        out.append(r)
    return out


def brief(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "place": r["place"], "grade": r["grade"], "result": r["result"], "title": r["title"], "employer": r["employer"],
            "years": r["years"], "location": r["location"], "certifications": [c[:48] for c in r["certifications"][:3]], "cluster": r["cluster"], "signature": r["signature"],
            "profile": r["profile"], "rating": r["rating"], "fit_tier": r["fit_tier"]}


SORTS = {"place": lambda r: (r["place"] is None, r["place"] or 0), "rating": lambda r: -(r["rating"] or -1e9), "years": lambda r: -(r["years"] or -1),
         "name": lambda r: r["name"].lower(), "fit": lambda r: (r["fit_rank"] is None, r["fit_rank"] or 0)}


def mini(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "place": r["place"], "grade": r["grade"], "rating": r["rating"], "signature": r["signature"], "profile": r["profile"]}


def search(s: Snapshot, sort: str = "place", limit: int = 25, offset: int = 0, **flt) -> dict:
    sort = sort if sort in SORTS or sort.startswith("score:") else "place"
    if sort.startswith("score:"):
        cat = next((c for c in s.cat_names if sort[6:].lower() in c.lower()), None)
        if not cat:
            raise DataError(f"Unknown category in sort '{sort}'. Categories: {', '.join(s.cat_names)}")
        key = lambda r: -(r["profile"].get(cat, -1))
    else:
        key = SORTS[sort]
    rows = sorted(select(s, **flt), key=key)
    limit = max(1, min(limit, MAX_ROWS))
    return {"matched": len(rows), "of": len(s.rows), "showing": f"{offset + 1}-{min(offset + limit, len(rows))}" if rows else "0", "sorted_by": sort,
            "candidates": [brief(r) for r in rows[offset: offset + limit]]}


# ───────────────────────── resolving candidates ─────────────────────────
def resolve(s: Snapshot, ref: str) -> dict:
    t = ref.strip().lower()
    exact = [r for r in s.rows if r["id"] == ref or r["id"].startswith(t) and len(t) >= 8 or r["name"].lower() == t or (r["email"] or "").lower() == t]
    if len(exact) == 1:
        return exact[0]
    near = exact or [r for r in s.rows if t in r["name"].lower() or t in (r["email"] or "").lower() or t in r["file"].lower()]
    if len(near) == 1:
        return near[0]
    if not near:
        raise DataError(f"No candidate matches '{ref}'. Try search_candidates with part of the name, employer or skill.")
    raise DataError(f"'{ref}' matches {len(near)} candidates; use an id: " + "; ".join(f"{r['name']} [{r['id']}]" for r in near[:8]))


def duels_of(store: Store, s: Snapshot) -> list[dict]:
    """Every duel of the tournament by candidate id, from its CSV export (names are mapped back to ids)."""
    if not s.tournament:
        return []
    tid = s.tournament["id"]
    text = store._cached(("duels", tid), lambda: store.api.http.get(f"/tournaments/{tid}/export", params={"format": "csv", "sheet": "duels"}).text, 120)
    ids = defaultdict(list)
    for r in s.rows:
        ids[r["name"]].append(r["id"])
    out = []
    for d in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        a, b, w = ids.get(d["candidate_a"], [None])[0], ids.get(d["candidate_b"], [None])[0], ids.get(d["winner"], [None])[0]
        out.append({"stage": int(d["stage"]) if d["stage"] else None, "label": d["label"], "a": a, "b": b, "winner": w, "a_score": float(d["a_score"]), "b_score": float(d["b_score"]),
                    "summary": d["summary"]})
    return out


def candidate(store: Store, s: Snapshot, ref: str) -> dict:
    r = resolve(s, ref)
    record = []
    for d in duels_of(store, s):
        if r["id"] in (d["a"], d["b"]):
            mine, theirs = (d["a_score"], d["b_score"]) if d["a"] == r["id"] else (d["b_score"], d["a_score"])
            opp = s.by_id.get(d["b"] if d["a"] == r["id"] else d["a"], {})
            record.append({"stage": d["stage"], "opponent": opp.get("name"), "opponent_id": opp.get("id"), "score": mine, "opponent_score": theirs,
                           "result": "won" if d["winner"] == r["id"] else "lost", "why": (d["summary"] or "")[:260]})
    return {"candidate": {k: v for k, v in r.items() if k not in ("pz",)}, "tournament": (s.tournament or {}).get("name"), "duels": record,
            "pool_context": {"profile_pool_average": _pool_mean(s), "candidates_in_pool": len(s.rows)}}


def _pool_mean(s: Snapshot) -> dict:
    have = [r for r in s.rows if r["profile"]]
    return {c: round(sum(r["profile"].get(c, 0) for r in have) / (len(have) or 1), 2) for c in s.cat_names}


# ───────────────────────── comparisons ─────────────────────────
def compare(store: Store, s: Snapshot, refs: list[str], reasons: bool = True) -> dict:
    if not 2 <= len(refs) <= 6:
        raise DataError("Give between 2 and 6 candidates to compare.")
    rows = [resolve(s, x) for x in refs]
    table = {k: [r[k] for r in rows] for k in ("name", "place", "grade", "result", "title", "employer", "years", "location", "education", "certifications", "skills",
                                              "previous_companies", "cluster", "signature", "rating", "wins", "losses")}
    out: dict = {"candidates": [{"id": r["id"], "name": r["name"]} for r in rows], "side_by_side": table,
                 "profile_by_category": {c: [r["profile"].get(c) for r in rows] for c in s.cat_names}, "pool_average": _pool_mean(s),
                 "ranking_by_rating": [r["name"] for r in sorted(rows, key=lambda r: -(r["rating"] or 0))]}
    if reasons and s.tournament:
        pairs = [(rows[i], rows[j]) for i in range(len(rows)) for j in range(i + 1, len(rows))][:10]
        tid, h2h = s.tournament["id"], []
        for a, b in pairs:
            d = store.api.get(f"/tournaments/{tid}/headtohead?a={a['id']}&b={b['id']}")
            item = {"a": a["name"], "b": b["name"], "kind": d["kind"], "verdict": d["verdict"], "p_a_beats_b": d["model"]["p_a_beats_b"], "met": d["kind"] == "direct"}
            if d["kind"] == "direct":
                x = d["duels"][0]
                item.update({"a_score": x["a_total"], "b_score": x["b_total"], "categories": x["categories"], "decided_most_by": x["biggest_swing"],
                             "judge_reasons": [{"category": t["category"], "text": t["text"][:420], "quotes_verified": f"{t['quotes_verified']}/{t['quotes_total']}"} for t in x["turns"] if t["speaker"] == "judge"]})
            elif d["kind"] == "profile":
                item.update({"never_met": True, "category_averages": d["profile"]["categories"],
                             "evidence": [{"who": e["name"], "category": e["category"], "score": e["score"], "text": e["text"][:300]} for e in d.get("evidence", [])]})
            h2h.append(item)
        out["head_to_head"] = h2h
    out["chart_svg"] = charts.svg_radar("Performance profile", [short(c) for c in s.cat_names], {r["name"]: [r["profile"].get(c, 0) for c in s.cat_names] for r in rows}) if s.cat_names else ""
    return out


# ───────────────────────── leaderboard, objective, funnel ─────────────────────────
def objective(s: Snapshot) -> dict:
    t = s.tournament
    if not t:
        return {"tournament": None, "note": "No finished tournament yet.", "runs": [{"id": x["id"], "name": x["name"], "status": x["status"], "entrants": x["entrants"]} for x in s.runs]}
    return {"tournament": {"id": t["id"], "name": t["name"], "status": t["status"], "kind": t.get("run_kind"), "date": t.get("at")}, "objective": t["criteria"],
            "categories": s.cats, "candidates": len(t["entrants"]), "duels": (s.results or {}).get("duel_count"),
            "how_decided": "Knockout of head-to-head duels. Each duel is judged twice (CVs in both orders) on the weighted categories (0-10), scores averaged; a third judgement breaks a tie.",
            "grades": (s.results or {}).get("grades"), "runs": [{"id": x["id"], "name": x["name"], "status": x["status"], "entrants": x["entrants"], "played": x["played"]} for x in s.runs]}


def leaderboard(s: Snapshot, limit: int = 20, group_by: str = "none") -> dict:
    rows = sorted([r for r in s.rows if r["place"]], key=lambda r: r["place"])
    if group_by == "grade":
        return {"objective": (s.tournament or {}).get("criteria"), "grades": {g: [brief(r) for r in rows if r["grade"] == g][:limit] for g in ["A+", "A", "B", "C", "D", "E"]},
                "counts": dict(Counter(r["grade"] for r in rows))}
    if group_by == "cluster":
        return {"objective": (s.tournament or {}).get("criteria"), "clusters": {c: [brief(r) for r in rows if r["cluster"] == c][:limit] for c in sorted({r["cluster"] for r in rows})}}
    return {"objective": (s.tournament or {}).get("criteria"), "categories": s.cat_names, "total_ranked": len(rows), "leaderboard": [brief(r) for r in rows[:limit]]}


def funnel(s: Snapshot) -> dict:
    ip, st = s.intake or {}, (s.intake or {}).get("steps", {})
    merged = len((s.duplicates or {}).get("merged", []))
    steps: list[tuple[str, int, str]] = []
    if ip.get("total"):
        steps.append(("Files found", ip["total"], "CV files in the source folder, duplicates and non-CVs included"))
    steps.append(("Unique candidates read", len(s.rows), f"identical files collapse into one candidate; {merged} merged as duplicates" if merged else "identical files collapse into one candidate"))
    if st.get("details"):
        steps.append(("Details extracted", st["details"]["done"] + st["details"]["flagged"], f"{st['details']['flagged']} with flags (a value could not be verified)"))
    if st.get("check"):
        steps.append(("Double-checked clean", st["check"]["done"], f"{st['check']['flagged']} flagged for review"))
    if s.tiers:
        steps.append(("Strong fit (rule-based)", s.tiers.get("strong", 0), f"possible: {s.tiers.get('possible', 0)}, unlikely: {s.tiers.get('unlikely', 0)}"))
    if s.tournament:
        ent = [r for r in s.rows if r["place"]]
        steps.append(("Entered the tournament", len(ent), s.tournament["name"]))
        last = max((r["exit_stage"] or 0) for r in ent) if ent else 0
        for k in range(1, last + 1):
            steps.append((f"Reached stage {k}", sum(1 for r in ent if r["exit_stage"] is None or r["exit_stage"] >= k), "byes carry through stages with an odd count" if k > 1 else "everyone starts here"))
        steps.append(("Champion", sum(1 for r in ent if r["result"] == "Champion"), ""))
    top, prev, out = steps[0][1] if steps else 0, None, []
    for name, n, note in steps:
        out.append({"stage": name, "count": n, "pct_of_first": round(100 * n / top, 1) if top else None, "pct_of_previous": round(100 * n / prev, 1) if prev else None,
                    "dropped": (prev - n) if prev is not None and prev >= n else None, "note": note})
        prev = n
    items = [(o["stage"], o["count"]) for o in out]
    return {"funnel": out, "chart_ascii": charts.ascii_bars(items), "chart_mermaid": charts.mermaid_bars("Funnel", items), "chart_svg": charts.svg_bars("Funnel", items)}


# ───────────────────────── aggregates, cross tabs, charts ─────────────────────────
EDU = [("PhD", r"ph\.?d|doctor"), ("Master's", r"master|m\.?tech|m\.?sc|mba|m\.?e\b|mca|pgdm|post.?graduate"), ("Bachelor's", r"bachelor|b\.?tech|b\.?e\b|b\.?sc|bca|b\.?com|graduate"), ("Diploma", r"diploma")]


def _band(y):
    return "Unknown" if y is None else "0-5 yrs" if y < 5 else "5-10 yrs" if y < 10 else "10-15 yrs" if y < 15 else "15-20 yrs" if y < 20 else "20+ yrs"


def facets(s: Snapshot, subgroup_k: int = 6) -> dict:
    memo: dict = {}

    def sub():
        if "m" not in memo:
            memo["m"] = subgroups_map(s, subgroup_k)      # only computed when a question groups by subgroup
        return memo["m"]
    norm = lambda l: [x.strip().upper() for x in l] or ["None listed"]
    return {
        "cluster": lambda r: [r["cluster"]], "grade": lambda r: [r["grade"] or "Not graded"], "fit_tier": lambda r: [r["fit_tier"]], "signature": lambda r: [r["signature"]],
        "certification": lambda r: norm(r["certifications"]), "framework": lambda r: norm(r["frameworks"]), "skill": lambda r: norm(r["skills"]),
        "employer": lambda r: [r["employer"].strip() or "Unknown"], "previous_company": lambda r: norm(r["previous_companies"]),
        "location": lambda r: [(r["location"].split(",")[0].strip() or "Unknown")], "years_band": lambda r: [_band(r["years"])],
        "education_level": lambda r: [next((n for n, p in EDU if any(re.search(p, e, re.IGNORECASE) for e in r["education"])), "Unknown" if not r["education"] else "Other")],
        "exit_stage": lambda r: ["Champion" if r["result"] == "Champion" else f"Out in stage {r['exit_stage']}" if r["exit_stage"] else "Not in tournament"],
        "subgroup": lambda r: [sub().get(r["id"], "Ungrouped")],
    }


def _metrics(s: Snapshot, rs: list[dict]) -> dict:
    yrs = [r["years"] for r in rs if r["years"] is not None]
    rt = [r["rating"] for r in rs if r["rating"] is not None]
    w, l = sum(r["wins"] for r in rs), sum(r["losses"] for r in rs)
    m = {"count": len(rs), "avg_years": round(sum(yrs) / len(yrs), 1) if yrs else None, "avg_rating": round(sum(rt) / len(rt)) if rt else None,
         "win_rate": round(w / (w + l), 3) if w + l else None, "top16": sum(1 for r in rs if r["place"] and r["place"] <= 16), "best_place": min((r["place"] for r in rs if r["place"]), default=None),
         "with_education": sum(1 for r in rs if r["education"]), "with_certifications": sum(1 for r in rs if r["certifications"])}
    for c in s.cat_names:
        v = [r["profile"][c] for r in rs if c in r["profile"]]
        m["avg_" + slug(c)] = round(sum(v) / len(v), 2) if v else None
    return m


def aggregate(s: Snapshot, group_by: str, metric: str = "count", limit: int = 15, min_count: int = 1, subgroup_k: int = 6, **flt) -> dict:
    fs = facets(s, subgroup_k)
    if group_by not in fs:
        raise DataError(f"group_by must be one of: {', '.join(fs)}")
    rows = select(s, **flt)
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for g in fs[group_by](r):
            buckets[g].append(r)
    table = [{"group": g, "share_pct": round(100 * len(rs) / (len(rows) or 1), 1), **_metrics(s, rs)} for g, rs in buckets.items() if len(rs) >= min_count]
    if metric not in (table[0] if table else {"count": 0}):
        raise DataError(f"metric must be one of: {', '.join(table[0]) if table else 'count'}")
    table.sort(key=lambda t: (t[metric] is None, -(t[metric] or 0)))
    table = table[:max(1, limit)]
    items = [(t["group"], float(t[metric] or 0)) for t in table]
    title = f"{metric} by {group_by}"
    return {"group_by": group_by, "metric": metric, "candidates_considered": len(rows), "groups": table, "chart_ascii": charts.ascii_bars(items), "chart_mermaid": charts.mermaid_bars(title, items),
            "chart_vega_lite": charts.vega_bars(title, items, group_by, metric), "chart_svg": charts.svg_bars(title, items)}


def crosstab(s: Snapshot, rows_by: str, cols_by: str, limit: int = 10, **flt) -> dict:
    fs = facets(s)
    for k in (rows_by, cols_by):
        if k not in fs:
            raise DataError(f"Use one of: {', '.join(fs)}")
    cand = select(s, **flt)
    cells: Counter = Counter()
    rc: Counter = Counter()
    cc: Counter = Counter()
    for r in cand:
        for a in fs[rows_by](r):
            for b in fs[cols_by](r):
                cells[(a, b)] += 1
                rc[a] += 1
                cc[b] += 1
    rl, cl = [k for k, _ in rc.most_common(limit)], [k for k, _ in cc.most_common(limit)]
    return {"rows": rows_by, "columns": cols_by, "candidates_considered": len(cand), "column_labels": cl, "matrix": [{"row": a, **{b: cells.get((a, b), 0) for b in cl}} for a in rl]}


def chart(s: Snapshot, kind: str = "bar", group_by: str = "cluster", metric: str = "count", color_by: str = "cluster", limit: int = 12, **flt) -> dict:
    if kind == "scatter":
        fs = facets(s)
        if color_by not in fs:
            raise DataError(f"color_by must be one of: {', '.join(fs)}")
        pts = [{"x": r["x"], "y": r["y"], "group": fs[color_by](r)[0], "label": f"{r['name']} ({r['grade'] or '-'})"} for r in select(s, **flt) if r["x"] is not None]
        counts = Counter(p["group"] for p in pts)
        return {"kind": "scatter", "points": len(pts), "colored_by": color_by, "legend": dict(counts.most_common(16)),
                "note": "Each dot is a candidate placed by CV text similarity: dots close together read alike.", "svg": charts.svg_scatter(f"Semantic map by {color_by}", pts)}
    a = aggregate(s, group_by, metric, limit, **flt)
    return {"kind": "bar", "title": f"{metric} by {group_by}", "svg": a["chart_svg"], "mermaid": a["chart_mermaid"], "vega_lite": a["chart_vega_lite"], "ascii": a["chart_ascii"], "data": a["groups"]}


# ───────────────────────── semantic neighbours, subgroups, near-equals ─────────────────────────
def _feat(s: Snapshot, rows: list[dict], w: float) -> list[list[float]]:
    def pct(vals):
        known = sorted(v for v in vals if v is not None)
        med = known[len(known) // 2] if known else 0
        return [((sum(1 for k in known if k < (v if v is not None else med)) + sum(1 for k in known if k == (v if v is not None else med)) / 2) / (len(known) or 1) - .5) * 2 for v in vals]
    perf = [pct([r["pz"][i] if r["pz"] else None for r in rows]) for i in range(len(s.cat_names))]
    extra = [pct([r["years"] for r in rows]), pct([len(r["certifications"]) for r in rows]), pct([len(r["skills"]) for r in rows])]
    return [[r["x"], r["y"], r["z"], *[0.35 * w * f[i] for f in perf + extra]] for i, r in enumerate(rows)]


def similar(s: Snapshot, ref: str, n: int = 8, score_weight: float = 1.0) -> dict:
    me = resolve(s, ref)
    rows = [r for r in s.rows if r["x"] is not None]
    X = _feat(s, rows, score_weight)
    i0 = next(i for i, r in enumerate(rows) if r["id"] == me["id"])
    dist = sorted(((math.dist(X[i0], x), r) for r, x in zip(rows, X, strict=True) if r["id"] != me["id"]), key=lambda t: t[0])[:max(1, min(n, 25))]
    return {"to": me["name"], "basis": "CV text similarity (semantic map) plus performance profile, years, certifications and skills" if score_weight else "CV text similarity only",
            "similar": [{**brief(r), "distance": round(d, 3)} for d, r in dist]}


def subgroups_map(s: Snapshot, k: int = 6, score_weight: float = 2.0) -> dict[str, str]:
    import numpy as np
    from sklearn.cluster import KMeans
    rows = [r for r in s.rows if r["x"] is not None]
    if len(rows) < k * 2:
        return {}
    X = np.array(_feat(s, rows, score_weight))
    lab = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(X)
    tok = lambda r: {t.upper() for t in [*r["skills"], *r["certifications"], *r["frameworks"]]}
    pool = Counter(t for r in rows for t in tok(r))
    out: dict[str, str] = {}
    for c in range(k):
        mem = [r for r, l in zip(rows, lab, strict=True) if l == c]
        cnt = Counter(t for r in mem for t in tok(r))
        top = sorted(((n / len(mem) / (pool[t] / len(rows)) * math.log(n + 1), t) for t, n in cnt.items() if n >= 3 and pool[t] >= 4), reverse=True)[:2]
        z = [sum(r["pz"][i] for r in mem if r["pz"]) / (sum(1 for r in mem if r["pz"]) or 1) for i in range(len(s.cat_names))]
        up, down = [short(n) for n, v in zip(s.cat_names, z, strict=True) if v > .35], [short(n) for n, v in zip(s.cat_names, z, strict=True) if v < -.35]
        tag = (("▲ " + ", ".join(up)) if up else "") + (" · " if up and down else "") + (("▼ " + ", ".join(down)) if down else "")
        name = f"{c + 1}. {tag + ' - ' if tag else ''}{' · '.join(t for _, t in top) or str(len(mem)) + ' candidates'}"
        for r in mem:
            out[r["id"]] = name
    return out


def subgroups(s: Snapshot, k: int = 6) -> dict:
    m = subgroups_map(s, k)
    if not m:
        raise DataError("Too few candidates on the semantic map to split into that many groups.")
    g: dict[str, list[dict]] = defaultdict(list)
    for r in s.rows:
        if r["id"] in m:
            g[m[r["id"]]].append(r)
    return {"k": k, "basis": "CV text position + performance profile + years, certifications, skills", "subgroups": [
        {"name": n, **_metrics(s, rs), "examples": [x["name"] for x in sorted(rs, key=lambda x: x["place"] or 9e9)[:5]]} for n, rs in sorted(g.items())]}


def near_equal(s: Snapshot, rating_gap: float = 20, profile_apart: float = 1.0, min_size: int = 2) -> dict:
    rated = sorted([r for r in s.rows if r["rating"] is not None and r["profile"] and all(c in r["profile"] for c in s.cat_names)], key=lambda r: -r["rating"])
    groups: list[list[dict]] = []
    for r in rated:
        g = groups[-1] if groups else None
        if g:
            mean = [sum(x["profile"][c] for x in g) / len(g) for c in s.cat_names]
            d = math.sqrt(sum((r["profile"][c] - m) ** 2 for c, m in zip(s.cat_names, mean, strict=True)) / len(s.cat_names))
        if g and g[-1]["rating"] - r["rating"] <= rating_gap and d <= profile_apart:
            g.append(r)
        else:
            groups.append([r])
    lists = [g for g in groups if len(g) >= min_size]
    return {"rule": f"neighbours in rating order within {rating_gap} points whose category scores differ by at most {profile_apart} on average", "lists": [
        {"size": len(g), "rating_range": [round(g[-1]["rating"]), round(g[0]["rating"]) ],
         "top_beats_bottom_pct": round(100 / (1 + math.exp(-(g[0]["rating"] - g[-1]["rating"]) / 173.7))), "members": [mini(r) for r in g]} for g in lists],
        "candidates_in_lists": sum(len(g) for g in lists), "standing_apart": len(rated) - sum(len(g) for g in lists)}


# ───────────────────────── data quality and schema ─────────────────────────
def quality(store: Store, s: Snapshot) -> dict:
    n = len(s.rows) or 1
    cover = {k: sum(1 for r in s.rows if r[k]) for k in ("title", "employer", "previous_companies", "education", "skills", "certifications", "frameworks", "location", "years", "email", "phone")}
    out = {"candidates": len(s.rows), "field_coverage": {k: {"have": v, "pct": round(100 * v / n)} for k, v in cover.items()},
           "extraction": (s.intake or {}).get("steps"), "name_issues": [r["name"] for r in s.rows if re.search(r"[0-9@|]", r["name"]) or len(r["name"].strip()) < 3][:15]}
    if s.tournament:
        out["pipeline_checks"] = store.api.get(f"/tournaments/{s.tournament['id']}/sanity")
    return out


def describe(s: Snapshot) -> dict:
    return {"position": s.position["title"], "candidates": len(s.rows), "tournament": (s.tournament or {}).get("name"), "judged_categories": s.cat_names,
            "filters": {"query": "all words must appear in name/email/title/employer/skills/certs/education/location/CV file", "cluster": "substring of the semantic cluster label",
                        "grade": "A+,A,B,C,D,E (comma list)", "fit_tier": "strong,possible,unlikely", "certification|framework|skill|previous_company|education": "comma list, any match, case-insensitive substring",
                        "employer|location": "substring", "min_years|max_years": "years of experience", "top": "tournament place at most N", "signature": "e.g. 'Technical' or 'Balanced'",
                        "scores": "e.g. 'Security Leadership>=8, Risk<6' on the 0-10 category averages"},
            "group_by": list(facets(s)), "metrics": list(_metrics(s, s.rows)), "clusters": [{"label": c["label"], "size": c["size"], "terms": c.get("terms", [])[:6]} for c in s.clusters],
            "signature_values": sorted({r["signature"] for r in s.rows})}
