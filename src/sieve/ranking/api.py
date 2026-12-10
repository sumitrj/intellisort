from fastapi import APIRouter, Depends

from sieve.deps import actor_id, get_session
from sieve.ranking import service

router = APIRouter(prefix="/positions/{role_id}", tags=["ranking"])


@router.post("/rank")
def rank(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.rank_role(session, actor, role_id)


@router.get("/ranking")
def ranking(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.ranking(session, actor, role_id)
