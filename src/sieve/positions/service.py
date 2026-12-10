"""Stage 0 - Position creation: Role + JD + lens draft, frozen into an immutable lens version."""
from sqlalchemy.orm import Session

from sieve.services import service_for
from sieve.services.lens import freeze_lens

PARAM_FIELDS = ("name", "description", "type", "extraction_hint")


def row(obj) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


class PositionError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


class PositionService:
    def __init__(self, session: Session, actor):
        self.session, self.actor = session, actor

    def _s(self, table):
        return service_for(table, self.session, self.actor)

    def _draft(self, role_id):
        d = self._s("lens_draft").get(role_id)
        if d is None:
            raise PositionError("position not found")
        return d

    # ── F1: role + JD ──
    def create(self, title: str, jd: str) -> dict:
        role = self._s("role").create(title=title, owner_id=self.actor)
        v = self._s("jd_version").create(role.id, body=jd, created_by=self.actor)
        self._s("lens_draft").create(role_id=role.id, jd_version_id=v.id)
        return self.get(role.id)

    def edit_jd(self, role_id, body: str) -> dict:
        d = self._draft(role_id)
        v = self._s("jd_version").create(role_id, body=body, created_by=self.actor)
        self._s("lens_draft").update(d.role_id, jd_version_id=v.id)
        return self.get(role_id)

    def all(self) -> list[dict]:
        return [row(r) for r in self._s("role").list()]

    def get(self, role_id) -> dict:
        role, d = self._s("role").get(role_id), self._draft(role_id)
        pv, par = self._s("parameter_version"), self._s("parameter")
        return {
            "role": row(role),
            "jd": row(self._s("jd_version").get(d.jd_version_id)),
            "draft": {**row(d), "parameters": [
                row(v) | {"key": par.get(v.parameter_id).key}
                for v in (pv.get(i) for i in d.parameter_version_ids)]},
            "lens_versions": [row(v) for v in self._s("lens_version").list(role_id=role_id)],
        }

    # ── F2: details to look for (saved to the shared registry) ──
    def set_parameters(self, role_id, specs: list[dict]) -> dict:
        ids = []
        for sp in specs:
            p = (self._s("parameter").list(key=sp["key"]) or [self._s("parameter").create(key=sp["key"])])[0]
            latest = self._s("parameter_version").latest(p.id)
            fields = {f: sp.get(f) for f in PARAM_FIELDS}
            if latest and all(getattr(latest, f) == fields[f] for f in PARAM_FIELDS):
                ids.append(latest.id)  # unchanged -> reuse, no new registry version
            else:
                ids.append(self._s("parameter_version").create(
                    p.id, examples=sp.get("examples") or [], **fields).id)
        self._s("lens_draft").update(self._draft(role_id).role_id, parameter_version_ids=ids)
        return self.get(role_id)

    # ── F3 / F4 / review rules: stored inline in the draft until frozen ──
    def set_rules(self, role_id, rules: list[dict]) -> dict:
        self._s("lens_draft").update(self._draft(role_id).role_id, rules=rules)
        return self.get(role_id)

    def set_prompt(self, role_id, template: str, examples: list | None = None) -> dict:
        self._s("lens_draft").update(self._draft(role_id).role_id, prompt_template=template,
                                     prompt_examples=examples or [])
        return self.get(role_id)

    def set_review_rules(self, role_id, rules: list[dict]) -> dict:
        self._s("lens_draft").update(self._draft(role_id).role_id, review_rules=rules)
        return self.get(role_id)

    # ── F5: freeze ──
    def freeze(self, role_id) -> dict:
        d = self._draft(role_id)
        if not d.parameter_version_ids:
            raise PositionError("choose at least one detail to look for")
        if not d.prompt_template:
            raise PositionError("write the email style before freezing")
        mp = self._s("message_prompt").create()
        pv = self._s("message_prompt_version").create(
            mp.id, template=d.prompt_template, examples=d.prompt_examples)
        rule_ids = []
        for r in d.rules:
            pr = self._s("priority_rule").create()
            rule_ids.append(self._s("priority_rule_version").create(
                pr.id, kind=r["kind"], condition=r["condition"], effect=r["effect"]).id)
        lens = freeze_lens(self.session, self.actor, role_id, d.jd_version_id, pv.id,
                           list(d.parameter_version_ids), rule_ids)
        for rr in d.review_rules:
            rrule = self._s("review_rule").create()
            rv = self._s("review_rule_version").create(
                rrule.id, check_text=rr["check_text"], severity=rr.get("severity", "block"))
            self._s("lens_review_rule").create(lens_version_id=lens.id, review_rule_version_id=rv.id)
        return row(lens)
