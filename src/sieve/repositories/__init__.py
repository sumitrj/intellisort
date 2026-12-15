from sieve.repositories.base import Repository, VersionRepository


def _make(table: str, base: type[Repository], **attrs) -> type[Repository]:
    name = "".join(p.title() for p in table.split("_")) + "Repository"
    return type(name, (base,), {"table": table, **attrs})


# Mutable tables
_PLAIN = [
    "app_user", "role", "parameter", "priority_rule", "message_prompt", "review_rule",
    "source_batch", "candidate", "document", "application", "stage_run", "run_item",
    "lens_draft", "duplicate_pair", "tournament", "tournament_category",
    "tournament_entrant", "tournament_match", "tournament_turn", "tournament_score", "tournament_judgement", "comparison_match", "competition_heat", "result", "flag", "override", "outbox", "cluster", "cluster_member", "document_embedding",
]
# Append-only tables without version numbering
_IMMUTABLE = ["lens_parameter", "lens_rule", "lens_review_rule", "audit_event"]
# Version tables: (table, parent fk, parent entity holding current_version | None)
_VERSIONED = [
    ("jd_version", "role_id", None),
    ("lens_version", "role_id", None),
    ("parameter_version", "parameter_id", "parameter"),
    ("priority_rule_version", "rule_id", "priority_rule"),
    ("message_prompt_version", "prompt_id", "message_prompt"),
    ("review_rule_version", "review_rule_id", "review_rule"),
    ("candidate_version", "candidate_id", "candidate"),
    ("document_version", "document_id", "document"),
    ("email_version", "application_id", None),   # mutable fields (check_state, approval) – see below
    ("tournament_criteria_version", "tournament_id", None),
]

REPOSITORIES: dict[str, type[Repository]] = {t: _make(t, Repository) for t in _PLAIN}
REPOSITORIES |= {t: _make(t, Repository, immutable=True) for t in _IMMUTABLE}
REPOSITORIES |= {
    t: _make(t, VersionRepository, parent_fk=fk, parent_table=pt, immutable=t != "email_version")
    for t, fk, pt in _VERSIONED
}
