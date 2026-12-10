from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from sieve.deps import actor_id, get_session
from sieve.intake.api import router as intake
from sieve.intake.duplicates import DuplicateError
from sieve.intake.runner import IntakeError
from sieve.intake.source import SourceError
from sieve.mapping.api import router as mapping
from sieve.mapping.pipeline import MapError
from sieve.positions.api import router as positions
from sieve.positions.service import PositionError, row
from sieve.ranking.api import router as ranking
from sieve.ranking.service import RankingError
from sieve.services import service_for
from sieve.tournament.api import router as tournaments
from sieve.tournament.service import TournamentError

app = FastAPI(title="Sieve")
app.include_router(positions)  # each stage adds its own router here
app.include_router(intake)
app.include_router(ranking)
app.include_router(mapping)
app.include_router(tournaments)


@app.exception_handler(PositionError)
@app.exception_handler(IntakeError)
@app.exception_handler(SourceError)
@app.exception_handler(DuplicateError)
@app.exception_handler(RankingError)
@app.exception_handler(MapError)
@app.exception_handler(TournamentError)
def _bad_request(_: Request, e: Exception):
    return JSONResponse({"detail": str(e)}, status_code=422)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/me")
def me(session=Depends(get_session), actor=Depends(actor_id)):
    """Who is acting. Today a placeholder; the later login replaces `actor_id`, nothing else."""
    return row(service_for("app_user", session).get(actor))
