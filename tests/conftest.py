import pytest
from sqlalchemy.orm import Session

from sieve.db import get_engine
from sieve.services import service_for


@pytest.fixture
def session():
    """Each test runs in a transaction that is rolled back."""
    conn = get_engine().connect()
    tx = conn.begin()
    s = Session(conn, join_transaction_mode="create_savepoint")
    yield s
    s.close()
    tx.rollback()
    conn.close()


@pytest.fixture
def user(session):
    return service_for("app_user", session).create(email="t@x.io", name="T")


@pytest.fixture
def svc(session, user):
    return lambda table: service_for(table, session, actor=user.id)
