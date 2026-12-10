from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from sieve.deps import actor_id, get_session
from sieve.positions import wizards
from sieve.positions.service import PositionService

router = APIRouter(prefix="/positions", tags=["positions"])


class NewPosition(BaseModel):
    title: str = Field(min_length=1)
    jd: str = Field(min_length=20)


class JD(BaseModel):
    body: str = Field(min_length=20)


class ParameterSpec(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    description: str
    type: str = Field(pattern="^(number|text|list)$")
    extraction_hint: str | None = None
    examples: list = []


class RuleSpec(BaseModel):
    kind: str = Field(pattern="^(must_have|weight|tiebreaker)$")
    param: str
    op: str = Field(pattern="^(>=|<=|==|contains_any|contains_all)$")
    value: float | str | list[str]
    score: float | None = None


class Prompt(BaseModel):
    template: str = Field(min_length=10)
    examples: list[str] = []


class ReviewRule(BaseModel):
    check_text: str
    severity: str = Field(default="block", pattern="^(info|warn|block)$")


def svc(session=Depends(get_session), actor=Depends(actor_id)) -> PositionService:
    return PositionService(session, actor)


@router.post("", status_code=201)
def create(body: NewPosition, s: PositionService = Depends(svc)):
    return s.create(body.title, body.jd)


@router.get("")
def list_(s: PositionService = Depends(svc)):
    return s.all()


@router.get("/{role_id}")
def get(role_id: str, s: PositionService = Depends(svc)):
    return s.get(role_id)


@router.put("/{role_id}/jd")
def edit_jd(role_id: str, body: JD, s: PositionService = Depends(svc)):
    return s.edit_jd(role_id, body.body)


@router.post("/{role_id}/parameters/suggest")
def suggest_parameters(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return wizards.suggest_parameters(session, actor, role_id)


@router.put("/{role_id}/parameters")
def set_parameters(role_id: str, specs: list[ParameterSpec], s: PositionService = Depends(svc)):
    return s.set_parameters(role_id, [p.model_dump() for p in specs])


@router.post("/{role_id}/priorities/suggest")
def suggest_rules(role_id: str, session=Depends(get_session), actor=Depends(actor_id)):
    return wizards.suggest_rules(session, actor, role_id)


@router.put("/{role_id}/priorities")
def set_rules(role_id: str, rules: list[RuleSpec], s: PositionService = Depends(svc)):
    return s.set_rules(role_id, [wizards.to_rule(r.model_dump()) for r in rules])


@router.put("/{role_id}/message-prompt")
def set_prompt(role_id: str, body: Prompt, s: PositionService = Depends(svc)):
    return s.set_prompt(role_id, body.template, body.examples)


@router.put("/{role_id}/review-rules")
def set_review_rules(role_id: str, rules: list[ReviewRule], s: PositionService = Depends(svc)):
    return s.set_review_rules(role_id, [r.model_dump() for r in rules])


@router.post("/{role_id}/freeze", status_code=201)
def freeze(role_id: str, s: PositionService = Depends(svc)):
    return s.freeze(role_id)
