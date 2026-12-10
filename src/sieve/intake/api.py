from fastapi import APIRouter, Depends
from pydantic import BaseModel

from sieve.deps import actor_id, get_session
from sieve.intake import duplicates, runner
from sieve.intake import reset as reset_mod
from sieve.intake.source import describe, get_source

router = APIRouter(tags=["intake"])


class Start(BaseModel):
    address: str = ""      # a local path, a host path inside the CV folder, or a OneDrive link


@router.get("/sources/folders")
def folders():
    return get_source().folders()


@router.post("/sources/check")
def check(body: Start):
    return describe(body.address)


@router.post("/positions/{role_id}/intake", status_code=202)
def start(role_id: str, body: Start, session=Depends(get_session), actor=Depends(actor_id)):
    return runner.start(session, actor, role_id, body.address)


@router.post("/positions/{role_id}/intake/pause")
def pause(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return runner.pause(session, actor, role_id)


@router.get("/positions/{role_id}/uploads")
def uploads(role_id: str, session=Depends(get_session)):
    return runner.uploads(session, role_id)


class Confirm(BaseModel):
    confirm: bool = False


@router.post("/positions/{role_id}/intake/reset")
def reset(role_id: str, body: Confirm, session=Depends(get_session), actor=Depends(actor_id)):
    if not body.confirm:
        raise runner.IntakeError("Resetting clears this position's results. Confirm to go ahead.")
    return {"cleared": reset_mod.reset(session, actor, role_id)}


@router.get("/positions/{role_id}/intake")
def progress(role_id: str, session=Depends(get_session)):
    return runner.progress(session, role_id)


@router.get("/positions/{role_id}/candidates")
def candidates(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return runner.candidates(session, actor, role_id)


class Keep(BaseModel):
    keep: str


@router.get("/positions/{role_id}/duplicates")
def list_duplicates(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return duplicates.listing(session, actor, role_id)


@router.post("/positions/{role_id}/duplicates/scan")
def scan_duplicates(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    duplicates.detect(session, actor, role_id)
    return duplicates.listing(session, actor, role_id)


@router.post("/duplicates/{pair_id}/merge")
def merge(pair_id: str, body: Keep, session=Depends(get_session), actor=Depends(actor_id)):
    duplicates.merge(session, actor, pair_id, body.keep)
    return {"ok": True}


@router.post("/duplicates/{pair_id}/separate")
def separate(pair_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    duplicates.separate(session, actor, pair_id)
    return {"ok": True}


@router.post("/duplicates/{pair_id}/undo")
def undo(pair_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    duplicates.undo(session, actor, pair_id)
    return {"ok": True}
