from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sieve.db import get_models


class Repository:
    """CRUD over one table. Subclasses only set `table` (and flags)."""

    table: str
    immutable = False  # True: no update/delete (mirrors the DB append-only triggers)

    def __init__(self, session: Session):
        self.s = session

    @property
    def model(self):
        return getattr(get_models(), self.table)

    def get(self, pk: Any):
        return self.s.get(self.model, pk)

    def list(self, **filters):
        return self.s.scalars(select(self.model).filter_by(**filters)).all()

    def add(self, **values):
        obj = self.model(**values)
        self.s.add(obj)
        self.s.flush()
        return obj

    def update(self, pk: Any, **values):
        self._mutable()
        obj = self.get(pk)
        for k, v in values.items():
            setattr(obj, k, v)
        self.s.flush()
        return obj

    def delete(self, pk: Any) -> None:
        self._mutable()
        self.s.delete(self.get(pk))
        self.s.flush()

    def _mutable(self) -> None:
        if self.immutable:
            raise PermissionError(f"{self.table} is append-only")


class VersionRepository(Repository):
    """Append-only `<x>_version` rows. `add(parent_id, ...)` assigns the next version number
    and, if `parent_table` is set, points the parent's current_version at it."""

    immutable = True
    parent_fk: str
    parent_table: str | None = None

    def add(self, parent_id, **values):
        col = getattr(self.model, self.parent_fk)
        n = (self.s.scalar(select(func.max(self.model.version)).where(col == parent_id)) or 0) + 1
        obj = super().add(**{self.parent_fk: parent_id, "version": n}, **values)
        if self.parent_table:
            parent = self.s.get(getattr(get_models(), self.parent_table), parent_id)
            parent.current_version = n
            self.s.flush()
        return obj

    def latest(self, parent_id):
        col = getattr(self.model, self.parent_fk)
        return self.s.scalars(
            select(self.model).where(col == parent_id).order_by(self.model.version.desc()).limit(1)
        ).first()
