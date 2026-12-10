"""Start a position over. Clears everything this position derived from its CVs; never the CV files or the people.

Removed: results, flags, rankings, work items and runs, applications, duplicate decisions, the map.
Kept: candidates, documents and their versions (append-only, shared with other positions), the frozen
hiring criteria, and the audit log, which gets an entry saying what was cleared. Merges are undone first so no
candidate is left pointing at a merged-away record."""
from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.intake import duplicates
from sieve.intake.runner import IntakeError, is_running
from sieve.repositories import REPOSITORIES

RUNS = ("select sr.id from stage_run sr join lens_version lv on lv.id=sr.lens_version_id where lv.role_id=:r")
APPS = "select id from application where role_id=:r"
ITEMS = f"select id from run_item where stage_run_id in ({RUNS}) or application_id in ({APPS})"

# Children before parents. (label, sql)
STEPS = [
    ("overrides", f"delete from override where result_id in (select id from result where run_item_id in ({ITEMS}))"),
    ("results", f"delete from result where run_item_id in ({ITEMS})"),
    ("flags", f"delete from flag where run_item_id in ({ITEMS})"),
    ("emails", f"delete from outbox where application_id in ({APPS})"),
    ("emails", f"delete from email_version where application_id in ({APPS})"),
    ("map groups", (f"delete from cluster_member where application_id in ({APPS}) "
                   f"or cluster_id in (select id from cluster where stage_run_id in ({RUNS}))")),
    ("map groups", f"delete from cluster where stage_run_id in ({RUNS})"),
    ("work items", f"delete from run_item where id in ({ITEMS})"),
    ("runs", f"delete from stage_run where id in ({RUNS})"),
    ("duplicate decisions", "delete from duplicate_pair where role_id=:r"),
    ("candidates", f"delete from application where id in ({APPS})"),
]


def reset(session: Session, actor, role_id) -> dict:
    if is_running(role_id):
        raise IntakeError("Pause the run and wait for it to stop before resetting.")
    for p in duplicates.listing(session, actor, role_id)["merged"]:   # put merged-away candidates back first
        duplicates.undo(session, actor, p["id"])
    cleared: dict[str, int] = {}
    for label, sql in STEPS:
        cleared[label] = cleared.get(label, 0) + session.execute(text(sql), {"r": role_id}).rowcount
    session.execute(text("update source_batch set state='reset' where role_id=:r and state <> 'reset'"), {"r": role_id})
    REPOSITORIES["audit_event"](session).add(user_id=actor, action="reset", entity="position", entity_id=role_id,
                                             detail=cleared)
    return cleared
