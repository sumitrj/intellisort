import pytest
from sqlalchemy.exc import IntegrityError

from sieve.repositories import REPOSITORIES


def test_every_table_has_a_repository(session):
    from sieve.db import get_models
    tables = set(vars(get_models()))
    assert tables == set(REPOSITORIES)


def test_plain_crud_and_audit(svc, user):
    roles = svc("role")
    r = roles.create(title="Data Eng", owner_id=user.id)
    assert roles.get(r.id).title == "Data Eng"
    roles.update(r.id, title="Senior DE")
    assert [x.title for x in roles.list(owner_id=user.id)] == ["Senior DE"]
    rid = r.id
    roles.delete(rid)
    assert roles.get(rid) is None
    actions = [a.action for a in svc("role")._audit.list(entity="role", entity_id=r.id)]
    assert actions == ["create", "update", "delete"]


def test_versions_autonumber_and_bump_parent(svc):
    params, versions = svc("parameter"), svc("parameter_version")
    p = params.create(key="cloud_security")
    v1 = versions.create(p.id, name="Cloud", description="d", type="text")
    v2 = versions.create(p.id, name="Cloud sec", description="d", type="text")
    assert (v1.version, v2.version) == (1, 2)
    assert params.get(p.id).current_version == 2
    assert versions.latest(p.id).name == "Cloud sec"


def test_role_jd_versions_without_current_pointer(svc, user):
    r = svc("role").create(title="R", owner_id=user.id)
    jd = svc("jd_version")
    jd.create(r.id, body="v1", created_by=user.id)
    assert jd.create(r.id, body="v2", created_by=user.id).version == 2


def test_version_rows_are_append_only(svc, user):
    r = svc("role").create(title="R", owner_id=user.id)
    jd = svc("jd_version")
    v = jd.create(r.id, body="v1", created_by=user.id)
    with pytest.raises(PermissionError):
        jd.update(v.id, body="x")
    with pytest.raises(PermissionError):
        jd.delete(v.id)


def test_email_version_stays_editable_and_numbered(svc, user, session):
    r = svc("role").create(title="R", owner_id=user.id)
    c = svc("candidate").create()
    a = svc("application").create(candidate_id=c.id, role_id=r.id)
    emails = svc("email_version")
    e = emails.create(a.id, subject="s", body="b")
    emails.update(e.id, check_state="passed")
    assert emails.get(e.id).check_state == "passed"


def test_db_constraints_surface(svc, user, session):
    r = svc("role").create(title="R", owner_id=user.id)
    c = svc("candidate").create()
    svc("application").create(candidate_id=c.id, role_id=r.id)
    with pytest.raises(IntegrityError):
        svc("application").create(candidate_id=c.id, role_id=r.id)


def test_link_table_without_pk_of_its_own(svc, user):
    r = svc("role").create(title="R", owner_id=user.id)
    jd = svc("jd_version").create(r.id, body="b", created_by=user.id)
    mp = svc("message_prompt").create()
    pv = svc("message_prompt_version").create(mp.id, template="t")
    lens = svc("lens_version").create(r.id, jd_version_id=jd.id, prompt_version_id=pv.id)
    rr = svc("review_rule").create()
    rrv = svc("review_rule_version").create(rr.id, check_text="no salary talk")
    svc("lens_review_rule").create(lens_version_id=lens.id, review_rule_version_id=rrv.id)
    assert len(svc("lens_review_rule").list(lens_version_id=lens.id)) == 1
