from fastapi import APIRouter, Depends
from pydantic import BaseModel

from sieve.deps import actor_id, get_session
from sieve.mapping import service

router = APIRouter(tags=["map"])


class Rename(BaseModel):
    label: str


@router.post("/positions/{role_id}/map")
def build(role_id: str, force: bool = False, session=Depends(get_session), actor=Depends(actor_id)):
    return service.build(session, actor, role_id, force)


@router.get("/positions/{role_id}/map")
def view(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.view(session, actor, role_id)


@router.put("/clusters/{cluster_id}")
def rename(cluster_id: str, body: Rename, session=Depends(get_session), actor=Depends(actor_id)):
    service.rename(session, actor, cluster_id, body.label)
    return {"ok": True}
