import json

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from sieve.deps import actor_id, get_session
from sieve.tournament import compare, compete, export, schedule, service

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


class Compare(BaseModel):
    name: str | None = None
    criteria: str
    categories: list[Category]
    application_ids: list[str]
    exchanges: int = Field(default=1, ge=1, le=3)


@router.get("/tournaments/{tid}/standings")
def standings(tid: str, live: bool = False, session=Depends(get_session), actor=Depends(actor_id)):
    return compare.standings(session, actor, tid, live)


@router.get("/positions/{role_id}/criteria-library")
def criteria_library(role_id: str, session=Depends(get_session)):
    return compare.criteria_library(session, role_id)


@router.post("/positions/{role_id}/compare/preview")
def compare_preview(role_id: str, body: Compare, session=Depends(get_session), actor=Depends(actor_id)):
    return compare.preview(session, actor, role_id, body.application_ids, body.criteria,
                           [c.model_dump() for c in body.categories], body.exchanges)


@router.post("/positions/{role_id}/compare", status_code=201)
def compare_start(role_id: str, body: Compare, session=Depends(get_session), actor=Depends(actor_id)):
    tid = compare.create(session, actor, role_id, body.name, body.criteria, [c.model_dump() for c in body.categories],
                         body.application_ids, body.exchanges)
    session.commit()
    service.start(session, actor, tid)
    return {"id": tid}


class Rule(BaseModel):
    param: str
    op: str
    value: float | str | list[str]


class Selection(BaseModel):
    tiers: list[str] = []
    top: int | None = None
    rules: list[Rule] = []
    include: list[str] = []
    exclude: list[str] = []


class CompetitionPreview(BaseModel):
    selection: Selection = Selection()
    match_size: int = Field(default=2, ge=2, le=6)
    advance: int = Field(default=1, ge=1, le=5)
    criteria: str = ""
    categories: list[Category] = []
    exchanges: int = Field(default=1, ge=1, le=3)


class CompetitionBody(CompetitionPreview):
    name: str | None = None
    criteria: str
    categories: list[Category]


@router.post("/positions/{role_id}/competition/preview")
def competition_preview(role_id: str, body: CompetitionPreview, session=Depends(get_session), actor=Depends(actor_id)):
    return compete.preview(session, actor, role_id, body.selection.model_dump(), body.match_size, body.advance, body.criteria,
                           [c.model_dump() for c in body.categories], body.exchanges)


@router.post("/positions/{role_id}/competition", status_code=201)
def competition_start(role_id: str, body: CompetitionBody, session=Depends(get_session), actor=Depends(actor_id)):
    tid = compete.create(session, actor, role_id, body.name, body.selection.model_dump(), body.match_size, body.advance,
                         body.criteria, [c.model_dump() for c in body.categories], body.exchanges)
    session.commit()
    service.start(session, actor, tid)
    return {"id": tid}


@router.get("/tournaments/{tid}/results")
def results(tid: str, session=Depends(get_session), actor=Depends(actor_id)):
    return export.leaderboard(session, actor, tid)


@router.get("/tournaments/{tid}/headtohead")
def headtohead(tid: str, a: str, b: str, session=Depends(get_session), actor=Depends(actor_id)):
    return export.headtohead(session, actor, tid, a, b)


@router.get("/tournaments/{tid}/export")
def download(tid: str, format: str = "xlsx", sheet: str = "leaderboard", session=Depends(get_session), actor=Depends(actor_id)):
    if format == "csv":
        return Response(export.csv_text(session, actor, tid, sheet), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="tournament_{sheet}.csv"'})
    return Response(export.xlsx(session, actor, tid),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="tournament_results.xlsx"'})


class DuelPair(BaseModel):
    a: str
    b: str


@router.post("/tournaments/{tid}/headtohead/play", status_code=201)
def play_pair(tid: str, body: DuelPair, session=Depends(get_session), actor=Depends(actor_id)):
    new = export.play_duel(session, actor, tid, body.a, body.b)
    session.commit()
    service.start(session, actor, new)
    return {"id": new}


@router.get("/tournaments/{tid}/sanity")
def sanity(tid: str, session=Depends(get_session), actor=Depends(actor_id)):
    return export.sanity(session, actor, tid)


class SchedulePreview(BaseModel):
    selection: Selection = Selection()
    criteria: str = ""
    categories: list[Category] = []
    exchanges: int = Field(default=1, ge=1, le=3)
    goal: str = "full"
    top: int | None = None


class ScheduleBody(SchedulePreview):
    name: str | None = None
    criteria: str
    categories: list[Category]


@router.post("/positions/{role_id}/schedule/preview")
def schedule_preview(role_id: str, body: SchedulePreview, session=Depends(get_session), actor=Depends(actor_id)):
    return schedule.preview(session, actor, role_id, body.selection.model_dump(), body.criteria, [c.model_dump() for c in body.categories], body.exchanges, body.goal, body.top)


@router.post("/positions/{role_id}/schedule", status_code=201)
def schedule_start(role_id: str, body: ScheduleBody, session=Depends(get_session), actor=Depends(actor_id)):
    tid = schedule.create(session, actor, role_id, body.name, body.selection.model_dump(), body.criteria, [c.model_dump() for c in body.categories], body.exchanges, body.goal, body.top)
    session.commit()
    service.start(session, actor, tid)
    return {"id": tid}
