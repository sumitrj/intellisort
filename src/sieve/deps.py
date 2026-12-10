from fastapi import Depends
from sqlalchemy.orm import Session

from sieve.db import get_engine
from sieve.services import service_for

ADMIN_EMAIL = "admin@sieve.local"


def get_session():
    with Session(get_engine()) as session:
        yield session
        session.commit()


def actor_id(session: Session = Depends(get_session)):
    """Placeholder until the Open WebUI login is wired: everyone acts as the admin user."""
    users = service_for("app_user", session)
    admin = users.list(email=ADMIN_EMAIL) or [users.create(email=ADMIN_EMAIL, name="Admin", role="admin")]
    return admin[0].id
