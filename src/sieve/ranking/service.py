"""Stage 3 - Rank: applies the frozen lens's priority rules to each candidate's extracted details."""
import hashlib
import json

from sqlalchemy import text

from sieve.config import get_settings
from sieve.intake.stage import begin, finish, latest_item
from sieve.ranking.ranker import rank_one, sort_key
from sieve.services import service_for


class RankingError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


def _lens(session, actor, role_id):
    s = service_for("role", session, actor).get(role_id)
    if s is None or not s.current_lens_id:
        raise RankingError("Freeze the hiring criteria before ranking.")
    return service_for("lens_version", session, actor).get(s.current_lens_id)


def _rules_and_names(session, lens_id):
    rules = [{"kind": r.kind, "condition": r.condition, "effect": r.effect} for r in session.execute(text(
        "select rv.kind, rv.condition, rv.effect from lens_rule lr join priority_rule_version rv "
        "on rv.id=lr.rule_version_id where lr.lens_version_id=:l order by lr.position"), {"l": lens_id})]
    params = session.execute(text(
        "select pv.id, p.key, pv.name from lens_parameter lp join parameter_version pv on pv.id=lp.parameter_version_id "
        "join parameter p on p.id=pv.parameter_id where lp.lens_version_id=:l"), {"l": lens_id}).all()
    return rules, {p.key: p.name for p in params}, {p.id: p.key for p in params}


def _values(session, actor, app_id, lens_id, key_of) -> dict:
    s = lambda t: service_for(t, session, actor)
    det, chk = latest_item(session, app_id, "details", lens_id), latest_item(session, app_id, "check", lens_id)
    uncertain = {f.parameter_version_id for it in (det, chk) if it for f in s("flag").list(run_item_id=it.id)
                 if f.parameter_version_id}
    return {key_of[r.parameter_version_id]: {"value": r.value, "quote": r.evidence_quote,
                                             "uncertain": r.parameter_version_id in uncertain}
            for r in (s("result").list(run_item_id=det.id) if det else []) if r.parameter_version_id in key_of}


def _apps(session, role_id):
    return session.execute(text(
        "select a.id, cv.name, dv.filepath from application a join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
        "where a.role_id=:r and a.status <> 'duplicate'"), {"r": role_id}).all()


def rank_role(session, actor, role_id) -> dict:
    """Scores every candidate. Unchanged candidates are skipped; the work item records why each moved."""
    s = lambda t: service_for(t, session, actor)
    lens = _lens(session, actor, role_id)
    rules, names, key_of = _rules_and_names(session, lens.id)
    cfg = get_settings()
    run = s("stage_run").create(lens_version_id=lens.id, stage="rank", state="running")
    done = skipped = 0
    for a in _apps(session, role_id):
        values = _values(session, actor, a.id, lens.id, key_of)
        digest = hashlib.sha256(json.dumps([str(lens.id), values], sort_keys=True, default=str).encode()).hexdigest()
        item = begin(session, actor, run.id, a.id, digest)
        if item is None:
            skipped += 1
            continue
        out = rank_one(values, rules, names, cfg.tier_strong, cfg.tier_possible)
        s("result").create(run_item_id=item.id, kind="rank", value=out, inputs_hash=digest)
        finish(session, actor, item, False)
        done += 1
    s("stage_run").update(run.id, state="done")
    return {"ranked": done, "unchanged": skipped}


def ranking(session, actor, role_id) -> dict:
    """Latest rank per candidate, best first, with the full trace."""
    s = lambda t: service_for(t, session, actor)
    lens = _lens(session, actor, role_id)
    rows = []
    for a in _apps(session, role_id):
        item = latest_item(session, a.id, "rank", lens.id)
        res = next(iter(s("result").list(run_item_id=item.id, kind="rank")), None) if item else None
        if res is not None:
            rows.append({"application_id": str(a.id), "name": a.name or a.filepath, **res.value})
    rows.sort(key=lambda r: sort_key(r, r["name"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"rows": rows, "thresholds": {"strong": get_settings().tier_strong, "possible": get_settings().tier_possible}}
