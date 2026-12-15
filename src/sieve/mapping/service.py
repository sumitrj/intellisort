"""Stage 4 - Map: a pool-level stage. One work item per position pool, recomputed when the pool changes."""
import hashlib
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from sieve.intake.runner import candidates
from sieve.intake.stage import finish
from sieve.llm import complete_json
from sieve.mapping.pipeline import MapError, build_map
from sieve.ranking import service as ranking
from sieve.services import service_for

SYSTEM = (
    "You name groups of CVs for a recruiter. Given the strongest shared terms and a few member snippets, "
    "return a short plain label (2-4 words, a profession or specialism, no jargon like 'cluster') and a "
    "one or two sentence description of what these candidates have in common."
)
SCRUB = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\+?\d[\d\s().-]{8,}\d")


def _pool(session, role_id) -> list[dict]:
    rows = session.execute(text(
        "select a.id, cv.name, dv.filepath, dv.file_hash, dv.markdown from application a "
        "join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
        "where a.role_id=:r and a.status <> 'duplicate' order by a.id"), {"r": role_id}).all()
    return [{"id": r.id, "name": r.name or r.filepath, "hash": r.file_hash,
             "text": SCRUB.sub(" ", r.markdown or "")[:6000]} for r in rows]


def _digest(pool) -> str:
    return hashlib.sha256("|".join(sorted(p["hash"] for p in pool)).encode()).hexdigest()


def _latest(session, role_id):
    return session.execute(text(
        "select sr.id as run_id, ri.inputs_hash from run_item ri join stage_run sr on sr.id=ri.stage_run_id "
        "join lens_version lv on lv.id=sr.lens_version_id where lv.role_id=:r and sr.stage='map' "
        "and ri.state='done' and ri.attempts>0 order by sr.started_at desc limit 1"), {"r": role_id}).first()


def _describe(title: str, terms: list[str], snippets: list[str]) -> dict:
    schema = {"type": "object", "additionalProperties": False, "required": ["label", "description"],
              "properties": {"label": {"type": "string"}, "description": {"type": "string"}}}
    try:
        out = complete_json(SYSTEM, f"Open position: {title}\nStrongest shared terms: {', '.join(terms)}\n\n"
                            + "\n---\n".join(snippets), schema, "cluster", max_tokens=300)
        return {"label": out["label"].strip()[:60], "description": out["description"].strip()}
    except Exception:  # noqa: BLE001  a model hiccup must not lose the map: fall back to the terms
        return {"label": " / ".join(terms[:2]).title() or "Group",
                "description": f"Candidates whose CVs share: {', '.join(terms[:6])}."}


def build(session, actor, role_id, force: bool = False) -> dict:
    s = lambda t: service_for(t, session, actor)
    role = s("role").get(role_id)
    if role is None or not role.current_lens_id:
        raise MapError("Freeze the hiring criteria and read some CVs first.")
    pool = _pool(session, role_id)
    digest = _digest(pool)
    last = _latest(session, role_id)
    if last and last.inputs_hash == digest and not force:
        return {"built": False, "reason": "The candidates have not changed since the last map."}
    names = frozenset(w for p in pool for w in re.findall(r"[a-z]{2,}", p["name"].casefold()))
    res = build_map([p["text"] for p in pool], names)
    groups = {c: [i for i, lab in enumerate(res.labels) if lab == c] for c in res.terms}
    with ThreadPoolExecutor(max_workers=2) as ex:
        described = dict(zip(groups, ex.map(
            lambda c: _describe(role.title, res.terms[c], [pool[i]["text"][:350] for i in groups[c][:5]]),
            groups), strict=True))
    seen: set[str] = set()
    for c, d in described.items():      # two groups must never share a name: tell them apart by their top term
        if d["label"].casefold() in seen and res.terms[c]:
            d["label"] = f"{d['label']} ({res.terms[c][0]})"[:60]
        seen.add(d["label"].casefold())
    run = s("stage_run").create(lens_version_id=role.current_lens_id, stage="map", state="running")
    item = s("run_item").create(stage_run_id=run.id, inputs_hash=digest, state="running", attempts=1)
    for c, members in groups.items():
        cl = s("cluster").create(stage_run_id=run.id, label=described[c]["label"], terms=res.terms[c],
                                 description=described[c]["description"],
                                 x=float(res.xyz[members, 0].mean()), y=float(res.xyz[members, 1].mean()),
                                 z=float(res.xyz[members, 2].mean()))
        for i in members:
            s("cluster_member").create(cluster_id=cl.id, application_id=pool[i]["id"],
                                       x=float(res.xyz[i, 0]), y=float(res.xyz[i, 1]), z=float(res.xyz[i, 2]))
    finish(session, actor, item, False)
    s("stage_run").update(run.id, state="done")
    return {"built": True, "clusters": len(groups), "candidates": len(pool)}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def view(session, actor, role_id) -> dict:
    s = lambda t: service_for(t, session, actor)
    pool = _pool(session, role_id)
    last = _latest(session, role_id)
    if last is None:
        return {"state": "none", "pool": len(pool), "points": [], "clusters": [], "insights": []}
    rk = {r["application_id"]: r for r in ranking.ranking(session, actor, role_id)["rows"]}
    cand = candidates(session, actor, role_id)
    cols = {c["key"]: c["id"] for c in cand["columns"]}
    years_col = next((cid for k, cid in cols.items() if "year" in k), None)
    org_col = next((cid for k, cid in cols.items() if "employer" in k or "company" in k), None)
    byapp = {r["application_id"]: r for r in cand["rows"]}
    clusters, points = [], []
    for cl in s("cluster").list(stage_run_id=last.run_id):
        members = s("cluster_member").list(cluster_id=cl.id)
        mix, years, orgs, names = Counter(), [], Counter(), []
        for m in members:
            aid = str(m.application_id)
            r, c = rk.get(aid), byapp.get(aid)
            tier = r["tier"] if r else "unranked"
            mix[tier] += 1
            name = c["name"] if c else aid
            names.append(name)
            if c and years_col and (y := _num((c["values"].get(years_col) or {}).get("value"))) is not None:
                years.append(y)
            if c and org_col and (o := (c["values"].get(org_col) or {}).get("value")):
                orgs[str(o)] += 1
            points.append({"application_id": aid, "name": name, "x": m.x, "y": m.y, "z": m.z, "cluster_id": str(cl.id),
                           "tier": tier, "rank": r["rank"] if r else None})
        clusters.append({"id": str(cl.id), "label": cl.label, "description": cl.description, "terms": cl.terms,
                         "size": len(members), "x": cl.x, "y": cl.y, "z": cl.z, "tiers": dict(mix),
                         "avg_years": round(sum(years) / len(years), 1) if years else None,
                         "top_employer": orgs.most_common(1)[0][0] if orgs else None, "members": sorted(names)})
    clusters.sort(key=lambda c: -c["size"])
    strong = sum(c["tiers"].get("strong", 0) for c in clusters)
    insights = []
    if strong:
        top = max(clusters, key=lambda c: c["tiers"].get("strong", 0))
        insights.append(f"{top['tiers'].get('strong', 0)} of {strong} strong fits are in \"{top['label']}\".")
        none = [c["label"] for c in clusters if not c["tiers"].get("strong")]
        if none:
            insights.append("No strong fits in: " + ", ".join(f'"{n}"' for n in none) + ".")
    elif any(c["tiers"] for c in clusters):
        insights.append("No strong fits yet. Review the hiring criteria or add more CVs.")
    return {"state": "stale" if last.inputs_hash != _digest(pool) else "ready", "pool": len(pool),
            "points": points, "clusters": clusters, "insights": insights}


def rename(session, actor, cluster_id, label: str) -> None:
    if not label.strip():
        raise MapError("A group needs a name.")
    service_for("cluster", session, actor).update(cluster_id, label=label.strip()[:60])
