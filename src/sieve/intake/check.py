"""Step 3 - Double-check: a second model pass asks whether each quote supports its value.
It only flags; it never changes a value."""
import hashlib
import json

from sieve.intake.stage import begin, finish, latest_item
from sieve.llm import complete_json
from sieve.services import service_for

SYSTEM = (
    "You audit extracted CV details. For each item decide whether the quote, read on its own, "
    "supports the value exactly. Numbers must match what the quote says; a value that needs "
    "information not in the quote is NOT supported. Be strict, and give a one-line reason."
)


def _verify(items: dict) -> dict:
    verdict = {"type": "object", "additionalProperties": False, "required": ["supported", "reason"],
               "properties": {"supported": {"type": "boolean"}, "reason": {"type": "string"}}}
    schema = {"type": "object", "additionalProperties": False, "required": list(items),
              "properties": {k: verdict for k in items}}
    return complete_json(SYSTEM, json.dumps(items, indent=1), schema, "check")


def check_application(session, actor, run_id, lens, app) -> str:
    s = lambda t: service_for(t, session, actor)
    src = latest_item(session, app.id, "details", lens.id)
    values = [r for r in (s("result").list(run_item_id=src.id) if src else [])
              if r.kind == "value" and r.value is not None and r.evidence_quote]
    digest = hashlib.sha256(json.dumps([(str(r.id), r.value, r.evidence_quote) for r in values],
                                       sort_keys=True).encode()).hexdigest()
    item = begin(session, actor, run_id, app.id, digest)
    if item is None:
        return "skipped"
    by_id = {r.parameter_version_id: r for r in values}
    names = {s("parameter_version").get(pid).name: pid for pid in by_id}
    verdicts = _verify({n: {"value": by_id[pid].value, "quote": by_id[pid].evidence_quote}
                        for n, pid in names.items()}) if names else {}
    bad = {n: v["reason"] for n, v in verdicts.items() if not v["supported"]}
    for n, reason in bad.items():
        s("flag").create(run_item_id=item.id, parameter_version_id=names[n],
                         reason=f"the quote does not support this value - {reason}")
    finish(session, actor, item, bool(bad))
    return "flagged" if bad else "done"
