from sieve.config import get_settings
from sieve.services import service_for


def freeze_lens(session, actor, role_id, jd_version_id, prompt_version_id, parameter_version_ids,
                rule_version_ids=()):
    """Freeze definitions into an immutable lens version; parameters are chunked into
    extraction groups of at most `max_params_per_call`."""
    n = get_settings().max_params_per_call
    s = lambda t: service_for(t, session, actor)
    lens = s("lens_version").create(
        role_id, jd_version_id=jd_version_id, prompt_version_id=prompt_version_id,
        max_params_per_call=n,
    )
    for i, pv in enumerate(parameter_version_ids):
        s("lens_parameter").create(
            lens_version_id=lens.id, parameter_version_id=pv, group_no=i // n)
    for i, rv in enumerate(rule_version_ids):
        s("lens_rule").create(lens_version_id=lens.id, rule_version_id=rv, position=i)
    s("role").update(role_id, current_lens_id=lens.id)
    return lens
