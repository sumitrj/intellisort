import json

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from sieve.deps import actor_id, get_session
from sieve.tournament import service

router = APIRouter(tags=["tournaments"])


class Category(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    focus: str = Field(min_length=1)
    weight: float = Field(default=1, ge=1, le=3)


class Criteria(BaseModel):
    criteria: str = ""


class Entrants(BaseModel):
    application_ids: list[str]


class NewTournament(BaseModel):
    name: str | None = None
    criteria: str
    categories: list[Category]
    application_ids: list[str]
    exchanges: int = Field(default=1, ge=1, le=3)


class Judgement(BaseModel):
    pick: str
    note: str | None = None
    category_id: str | None = None


class Revision(BaseModel):
    criteria: str
    categories: list[Category]
    note: str | None = None


@router.get("/positions/{role_id}/tournaments")
def listing(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.listing(session, actor, role_id)


@router.post("/positions/{role_id}/tournaments/suggest-criteria")
def suggest_criteria(role_id: str, body: Entrants, session=Depends(get_session), actor=Depends(actor_id)):
    return {"criteria": service.suggest_criteria(session, actor, role_id, body.application_ids)}


@router.post("/positions/{role_id}/tournaments/suggest-categories")
def suggest_categories(role_id: str, body: Criteria, session=Depends(get_session), actor=Depends(actor_id)):
    return {"categories": service.suggest_categories(session, actor, role_id, body.criteria)}


@router.post("/positions/{role_id}/tournaments", status_code=201)
def create(role_id: str, body: NewTournament, session=Depends(get_session), actor=Depends(actor_id)):
    tid = service.create(session, actor, role_id, body.name, body.criteria, [c.model_dump() for c in body.categories],
                         body.application_ids, body.exchanges)
    session.commit()
    service.start(session, actor, tid)
    return {"id": tid}


@router.get("/tournaments/{tid}")
def get(tid: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.snapshot(session, actor, tid)


@router.post("/tournaments/{tid}/run")
def run(tid: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.start(session, actor, tid)


@router.get("/tournaments/{tid}/events")
def events(tid: str, request: Request, after: int = 0, last_event_id: str | None = Header(default=None)):
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    def stream():
        for e in service.events(tid, start):
            if e["type"] == "ping":
                yield ": keep-alive\n\n"
                continue
            yield f"id: {e['seq']}\ndata: {json.dumps(e, default=str)}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/matches/{match_id}/judgement", status_code=201)
def judge(match_id: str, body: Judgement, session=Depends(get_session), actor=Depends(actor_id)):
    return service.judge(session, actor, match_id, body.pick, body.note, body.category_id)


@router.post("/tournaments/{tid}/criteria/propose")
def propose(tid: str, session=Depends(get_session), actor=Depends(actor_id)):
    return service.propose_revision(session, actor, tid)


@router.put("/tournaments/{tid}/criteria")
def revise(tid: str, body: Revision, session=Depends(get_session), actor=Depends(actor_id)):
    return service.apply_revision(session, actor, tid, body.criteria, [c.model_dump() for c in body.categories], body.note)
