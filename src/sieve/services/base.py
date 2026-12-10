from uuid import UUID

from sqlalchemy.orm import Session

from sieve.repositories import REPOSITORIES, Repository, VersionRepository


class Service:
    """CRUD + audit trail over one repository. Subclass only to add domain behaviour."""

    def __init__(self, repo_cls: type[Repository], session: Session, actor=None):
        self.repo = repo_cls(session)
        self.actor = actor  # app_user.id of whoever is acting
        self._audit = REPOSITORIES["audit_event"](session)

    def _log(self, action: str, entity_id, **detail) -> None:
        self._audit.add(user_id=self.actor, action=action, entity=self.repo.table,
                        entity_id=entity_id, detail=detail)

    def create(self, *args, **values):
        obj = self.repo.add(*args, **values)
        self._log("create", getattr(obj, "id", None))
        return obj

    def get(self, pk):
        return self.repo.get(pk)

    def list(self, **filters):
        return self.repo.list(**filters)

    def update(self, pk, **values):
        obj = self.repo.update(pk, **values)
        self._log("update", getattr(obj, "id", None), fields=sorted(values))
        return obj

    def delete(self, pk) -> None:
        self.repo.delete(pk)
        self._log("delete", pk if isinstance(pk, UUID) else None, pk=str(pk))


class VersionService(Service):
    """create(parent_id, **fields) appends the next version."""

    def latest(self, parent_id):
        return self.repo.latest(parent_id)


def service_for(table: str, session: Session, actor=None) -> Service:
    repo_cls = REPOSITORIES[table]
    cls = VersionService if issubclass(repo_cls, VersionRepository) else Service
    return cls(repo_cls, session, actor)
