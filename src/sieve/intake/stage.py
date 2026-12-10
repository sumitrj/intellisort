"""Shared stage-contract helpers: idempotent work items and 'latest executed result' lookups."""
from sqlalchemy import select

from sieve.db import get_models
from sieve.services import service_for


def begin(session, actor, run_id, app_id, inputs_hash):
    """Create the work item for (run, application). Returns None when an executed item with the same
    inputs already finished: that item is recorded as skipped (attempts=0) so progress still counts it."""
    s = service_for("run_item", session, actor)
    if any(i.state in ("done", "flagged") and i.inputs_hash == inputs_hash and i.attempts > 0
           for i in s.list(application_id=app_id)):
        s.create(stage_run_id=run_id, application_id=app_id, inputs_hash=inputs_hash, state="done", attempts=0)
        return None
    return s.create(stage_run_id=run_id, application_id=app_id, inputs_hash=inputs_hash, state="running",
                    attempts=1)


def latest_item(session, app_id, stage, lens_id):
    """Most recent item of `stage` that actually ran for this application under this lens."""
    m = get_models()
    return session.scalars(
        select(m.run_item).join(m.stage_run, m.stage_run.id == m.run_item.stage_run_id)
        .where(m.run_item.application_id == app_id, m.stage_run.stage == stage,
               m.stage_run.lens_version_id == lens_id, m.run_item.attempts > 0)
        .order_by(m.stage_run.started_at.desc()).limit(1)
    ).first()


def finish(session, actor, item, flagged: bool):
    service_for("run_item", session, actor).update(item.id, state="flagged" if flagged else "done")
