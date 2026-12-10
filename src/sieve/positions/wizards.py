"""AI suggests, the person decides: both wizards only propose; nothing is saved here."""
from sieve.llm import complete_json
from sieve.services import service_for

TYPES = ["number", "text", "list"]
OPS = [">=", "<=", "==", "contains_any", "contains_all"]

PARAM_SYSTEM = (
    "You help HR define what to look for in CVs for a job. Propose 5-10 concrete, extractable "
    "details (facts a CV states), not opinions. Prefer REUSING an existing registry detail: if one "
    "means the same thing, return its exact key and set reuse=true. Otherwise invent a snake_case "
    "key and set reuse=false. type is number, text or list."
)
RULE_SYSTEM = (
    "You help HR decide what matters most when ranking candidates for a job. Using ONLY the given "
    "detail keys, propose 3-6 ranking rules. kind: must_have (gate, candidate fails without it), "
    "weight (adds points: set score 1-5), tiebreaker (orders equal candidates: score null). "
    "Each rule needs a short 'why' tied to the JD."
)


def _jd(session, actor, role_id) -> str:
    d = service_for("lens_draft", session, actor).get(role_id)
    return service_for("jd_version", session, actor).get(d.jd_version_id).body


def suggest_parameters(session, actor, role_id) -> list[dict]:
    pv, ps = service_for("parameter_version", session, actor), service_for("parameter", session, actor)
    registry = {p.key: pv.latest(p.id) for p in ps.list()}
    reg_text = "\n".join(f"- {k}: {v.name} - {v.description} [{v.type}]" for k, v in registry.items()) or "(empty)"
    item = {"type": "object", "additionalProperties": False,
            "required": ["key", "reuse", "name", "description", "type", "extraction_hint", "why"],
            "properties": {"key": {"type": "string"}, "reuse": {"type": "boolean"},
                           "name": {"type": "string"}, "description": {"type": "string"},
                           "type": {"enum": TYPES}, "extraction_hint": {"type": ["string", "null"]},
                           "why": {"type": "string"}}}
    schema = {"type": "object", "additionalProperties": False, "required": ["parameters"],
              "properties": {"parameters": {"type": "array", "items": item}}}
    out = complete_json(PARAM_SYSTEM,
                        f"Job description:\n{_jd(session, actor, role_id)}\n\nExisting registry:\n{reg_text}",
                        schema, "parameters", max_tokens=2500)["parameters"]
    for p in out:  # never trust reuse=true for a key that isn't in the registry
        if p["reuse"] and p["key"] in registry:
            v = registry[p["key"]]
            p.update(name=v.name, description=v.description, type=v.type, extraction_hint=v.extraction_hint)
        else:
            p["reuse"] = False
    return out


def suggest_rules(session, actor, role_id) -> list[dict]:
    d = service_for("lens_draft", session, actor).get(role_id)
    pv, ps = service_for("parameter_version", session, actor), service_for("parameter", session, actor)
    params = {ps.get(v.parameter_id).key: v for v in (pv.get(i) for i in d.parameter_version_ids)}
    if not params:
        return []
    listing = "\n".join(f"- {k}: {v.name} [{v.type}]" for k, v in params.items())
    item = {"type": "object", "additionalProperties": False,
            "required": ["kind", "param", "op", "value", "score", "why"],
            "properties": {"kind": {"enum": ["must_have", "weight", "tiebreaker"]},
                           "param": {"enum": list(params)}, "op": {"enum": OPS},
                           "value": {"anyOf": [{"type": "number"}, {"type": "string"},
                                               {"type": "array", "items": {"type": "string"}}]},
                           "score": {"type": ["number", "null"]}, "why": {"type": "string"}}}
    schema = {"type": "object", "additionalProperties": False, "required": ["rules"],
              "properties": {"rules": {"type": "array", "items": item}}}
    out = complete_json(RULE_SYSTEM, f"Job description:\n{_jd(session, actor, role_id)}\n\nDetails:\n{listing}",
                        schema, "rules", max_tokens=2000)["rules"]
    return [to_rule(r) | {"why": r["why"]} for r in out]


def to_rule(r: dict) -> dict:
    """Wizard/UI shape -> stored {kind, condition, effect}."""
    effect = {"must_have": {"gate": True}, "weight": {"score": r.get("score") or 1},
              "tiebreaker": {"order": "desc"}}[r["kind"]]
    return {"kind": r["kind"], "condition": {"param": r["param"], "op": r["op"], "value": r["value"]},
            "effect": effect}
