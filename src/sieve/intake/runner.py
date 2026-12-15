"""Runs Read -> Pick out details -> Double-check for every CV in a folder, in the background.

Every step is idempotent per item, so an interrupted run is resumed by simply starting it again:
unchanged files and finished items are skipped. One bad CV never stops the batch."""
import hashlib
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from sqlalchemy import text
from sqlalchemy.orm import Session

from sieve.config import get_settings
from sieve.db import get_engine
from sieve.intake.check import check_application
from sieve.intake.duplicates import detect
from sieve.intake.extract import extract_application, lens_groups
from sieve.intake.read import read_one
from sieve.intake.source import Source, SourceFile, files_of, resolve
from sieve.intake.stage import latest_item
from sieve.ranking.service import rank_role
from sieve.repositories import REPOSITORIES
from sieve.services import service_for

STAGES = ("read", "details", "check")


class IntakeError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


_pool: ThreadPoolExecutor | None = None
_coordinator = ThreadPoolExecutor(max_workers=2)
_active: dict[str, Future] = {}
_stop: dict[str, threading.Event] = {}   # set = finish what is running, take nothing new


_readers_pool: ThreadPoolExecutor | None = None


def _readers() -> ThreadPoolExecutor:
    global _readers_pool
    if _readers_pool is None:
        _readers_pool = ThreadPoolExecutor(max_workers=get_settings().read_concurrency)
    return _readers_pool


def _workers() -> ThreadPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=get_settings().model_concurrency)
    return _pool


def is_running(role_id) -> bool:
    f = _active.get(str(role_id))
    return bool(f and not f.done())


def start(session: Session, actor, role_id, address: str) -> dict:
    s = lambda t: service_for(t, session, actor)
    role = s("role").get(role_id)
    if role is None or not role.current_lens_id:
        raise IntakeError("Freeze the hiring criteria before reading CVs.")
    if is_running(role_id):
        raise IntakeError("CVs are already being read for this position.")
    source, folder, _ = resolve(address)
    files = files_of(source, folder)
    if not files:
        raise IntakeError("There are no readable CV files in that folder.")
    batch = s("source_batch").create(role_id=role_id, folder_link=address.strip() or "(top folder)", state="scanning", total_files=len(files), created_by=actor)
    runs = {st: s("stage_run").create(lens_version_id=role.current_lens_id, stage=st, state="running",
                                      batch_id=batch.id).id for st in STAGES}
    session.commit()  # worker threads use their own sessions and must see these rows
    stop = _stop[str(role_id)] = threading.Event()
    _active[str(role_id)] = _coordinator.submit(_run_batch, source, actor, role_id, role.current_lens_id, batch.id,
                                                runs, files, stop)
    return progress(session, role_id)


def pause(session: Session, actor, role_id) -> dict:
    """Stops taking new CVs. Work already in progress finishes (a model call cannot be recalled), so the state
    reads 'pausing' until it has; then 'paused'. Starting again resumes: finished CVs are skipped."""
    if not is_running(role_id):
        raise IntakeError("Nothing is running for this position.")
    _stop[str(role_id)].set()
    REPOSITORIES["audit_event"](session).add(user_id=actor, action="pause", entity="position", entity_id=role_id,
                                             detail={})
    return progress(session, role_id)


def _run_batch(source, actor, role_id, lens_id, batch_id, runs, files, stop):
    """Three bulk passes instead of one pass per CV: (1) read and OCR every file, many at once, with no model in the
    way; (2) the model picks out details for every candidate; (3) the model double-checks every candidate. The OCR
    is finished before the model starts, so the two never fight over the GPU, and the model works through its
    queue back to back."""
    ok = True
    try:
        found = list(_readers().map(lambda f: _read_file(source, actor, role_id, batch_id, runs, f, stop), files))
        apps = list({a: f.name for a, f in zip(found, files, strict=True) if a}.items())        # one entry per candidate, however many copies
        for stage in ("details", "check"):
            if stop.is_set():
                break
            list(_workers().map(lambda x, st=stage: _model_step(actor, lens_id, runs, st, x[0], x[1], stop), apps))
    except Exception:  # noqa: BLE001
        ok = False
    finally:
        with Session(get_engine()) as ses:
            try:
                detect(ses, actor, role_id)   # suggestions only; a person decides
                ses.commit()
                rank_role(ses, actor, role_id)   # deterministic and fast; unchanged candidates are skipped
                ses.commit()
            except Exception:  # noqa: BLE001
                ses.rollback()
            service_for("source_batch", ses, actor).update(
                batch_id, state="paused" if stop.is_set() else "ready" if ok else "failed")
            for rid in runs.values():
                service_for("stage_run", ses, actor).update(rid, state="cancelled" if stop.is_set() else "done")
            ses.commit()


_digest_locks: dict[str, threading.Lock] = {}
_digest_guard = threading.Lock()


def _digest_lock(digest: str) -> threading.Lock:
    with _digest_guard:
        return _digest_locks.setdefault(digest, threading.Lock())


def _record_failure(actor, runs, step: str, app_id, ref: str, why: str) -> None:
    with Session(get_engine()) as ses:
        s = lambda t: service_for(t, ses, actor)
        item = s("run_item").create(stage_run_id=runs[step], application_id=app_id, inputs_hash=ref, state="failed", attempts=1)
        s("flag").create(run_item_id=item.id, reason=why[:400])
        ses.commit()


def _read_file(source: Source, actor, role_id, batch_id, runs, f: SourceFile, stop: threading.Event):
    """Pass 1: one file -> candidate, document and application (text layer, or OCR for scans). Returns the application
    id, or None when the file could not be read (recorded as a to-do) or the run was paused."""
    if stop.is_set():
        return None
    try:
        data = source.read(f)
        digest = hashlib.sha256(data).hexdigest()
        with _digest_lock(digest), Session(get_engine()) as ses:      # identical copies are read once, one after the other
            s = lambda t: service_for(t, ses, actor)
            app, how = read_one(ses, actor, role_id, batch_id, f, data)
            if not s("run_item").list(stage_run_id=runs["read"], application_id=app.id):
                s("run_item").create(stage_run_id=runs["read"], application_id=app.id, state="done", inputs_hash=digest,
                                     attempts=0 if how == "known" else 1)
            ses.commit()
            return app.id
    except Exception as e:  # noqa: BLE001  one bad CV never stops the batch
        _record_failure(actor, runs, "read", None, f.ref, f"{f.name}: read failed - {e}")
        return None


def _model_step(actor, lens_id, runs, stage: str, app_id, name: str, stop: threading.Event) -> None:
    """Passes 2 and 3: one candidate through the model, for details or for the double-check."""
    if stop.is_set():
        return
    try:
        with Session(get_engine()) as ses:
            s = lambda t: service_for(t, ses, actor)
            app, lens = s("application").get(app_id), s("lens_version").get(lens_id)
            if stage == "details":
                extract_application(ses, actor, runs["details"], lens, lens_groups(ses, actor, lens), app)
            else:
                check_application(ses, actor, runs["check"], lens, app)
            ses.commit()
    except Exception as e:  # noqa: BLE001
        label = "picking out details" if stage == "details" else "double-check"
        _record_failure(actor, runs, stage, app_id, str(app_id), f"{name}: {label} failed - {e}")


def progress(session: Session, role_id) -> dict:
    b = session.execute(text("select id, state, total_files, folder_link from source_batch where role_id=:r "
                             "and state <> 'reset' order by created_at desc limit 1"), {"r": role_id}).first()
    if b is None:
        return {"state": "none", "total": 0, "steps": {}, "problems": []}
    counts: dict[str, dict] = {st: {"done": 0, "flagged": 0, "failed": 0} for st in STAGES}
    for stage, state, n in session.execute(text(
            "select sr.stage, ri.state, count(*) from run_item ri join stage_run sr on sr.id=ri.stage_run_id "
            "where sr.batch_id=:b group by 1,2"), {"b": b.id}):
        if state in counts[stage]:
            counts[stage][state] = n
    problems = [r[0] for r in session.execute(text(
        "select f.reason from flag f join run_item ri on ri.id=f.run_item_id join stage_run sr on sr.id=ri.stage_run_id "
        "where sr.batch_id=:b and ri.state='failed' order by f.id"), {"b": b.id})]
    if is_running(role_id):
        state = "pausing" if _stop[str(role_id)].is_set() else "running"
    else:
        state = {"scanning": "interrupted", "paused": "paused"}.get(b.state, "done")
    return {"state": state, "total": b.total_files, "folder": b.folder_link, "steps": counts, "problems": problems}


def uploads(session: Session, role_id) -> list[dict]:
    """The history of read operations for a position, newest first: who started each, when, and from where."""
    return [{"id": str(r.id), "at": r.created_at, "by": {"id": str(r.created_by) if r.created_by else None,
                                                         "name": r.name or "unknown"},
             "address": r.folder_link, "files": r.total_files, "state": r.state}
            for r in session.execute(text(
                "select b.id, b.created_at, b.created_by, u.name, b.folder_link, b.total_files, b.state "
                "from source_batch b left join app_user u on u.id=b.created_by where b.role_id=:r "
                "order by b.created_at desc"), {"r": role_id})]


def candidates(session: Session, actor, role_id) -> dict:
    s = lambda t: service_for(t, session, actor)
    role = s("role").get(role_id)
    if role is None or not role.current_lens_id:
        return {"columns": [], "rows": []}
    lens_id = role.current_lens_id
    columns = [dict(r._mapping) for r in session.execute(text(
        "select pv.id::text as id, p.key, pv.name, pv.type from lens_parameter lp "
        "join parameter_version pv on pv.id=lp.parameter_version_id join parameter p on p.id=pv.parameter_id "
        "where lp.lens_version_id=:l order by lp.group_no, pv.name"), {"l": lens_id})]
    apps = session.execute(text(
        "select a.id, c.id as cid, cv.name, cv.email, dv.filepath from application a "
        "join candidate c on c.id=a.candidate_id "
        "left join candidate_version cv on cv.candidate_id=c.id and cv.version=c.current_version "
        "join document d on d.candidate_id=c.id "
        "join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
        "where a.role_id=:r and a.status <> 'duplicate' order by lower(coalesce(cv.name, dv.filepath))"), {"r": role_id}).all()
    merged: dict[str, list[str]] = {}   # winner -> files of the duplicates folded into it
    for w, fp in session.execute(text(
            "select p.winner_id, dv.filepath from duplicate_pair p "
            "join document d on d.candidate_id = case when p.candidate_a=p.winner_id then p.candidate_b else p.candidate_a end "
            "join document_version dv on dv.document_id=d.id and dv.version=d.current_version "
            "where p.role_id=:r and p.status='merged'"), {"r": role_id}):
        merged.setdefault(str(w), []).append(fp)
    rows = []
    for a in apps:
        det, chk = latest_item(session, a.id, "details", lens_id), latest_item(session, a.id, "check", lens_id)
        values = {str(r.parameter_version_id): {"value": r.value, "quote": r.evidence_quote}
                  for r in (s("result").list(run_item_id=det.id) if det else [])}
        issues, notes = {}, []
        for it in (det, chk):
            for f in (s("flag").list(run_item_id=it.id) if it else []):
                (issues.setdefault(str(f.parameter_version_id), []) if f.parameter_version_id else notes).append(f.reason)
        rows.append({"application_id": str(a.id), "name": a.name or a.filepath, "email": a.email,
                     "file": a.filepath, "status": {"details": det.state if det else None,
                                                    "check": chk.state if chk else None},
                     "values": values, "issues": issues, "notes": notes, "also_files": merged.get(str(a.cid), [])})
    return {"columns": columns, "rows": rows}
