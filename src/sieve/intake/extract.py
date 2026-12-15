"""Step 2 - Pick out details: grouped LLM extraction. Every value must carry a quote found in the CV."""
import hashlib
import re

from sqlalchemy import JSON

from sieve.config import get_settings
from sieve.intake.chunks import Found, merge, part_label, split_chunks
from sieve.intake.stage import begin, finish
from sieve.llm import complete_json_fast as complete_json
from sieve.services import service_for

SYSTEM = (
    "You extract details from a CV. For each requested detail return its value and a quote copied "
    "verbatim from the CV that supports it. If the CV does not state it, return null for both. "
    "Never guess or infer beyond the text."
)
JSON_TYPES = {"number": "number", "text": "string", "list": {"type": "array", "items": {"type": "string"}}}


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip().casefold()


def _schema(params: list) -> dict:
    def one(p):
        t = JSON_TYPES[p.type]
        vt = t if isinstance(t, dict) else {"type": t}
        return {"type": "object", "additionalProperties": False, "required": ["value", "quote"],
                "properties": {"value": {"anyOf": [vt, {"type": "null"}]},
                               "quote": {"type": ["string", "null"]}}}
    return {"type": "object", "additionalProperties": False, "required": [p.name for p in params],
            "properties": {p.name: one(p) for p in params}}


def fit_to_context(markdown: str, limit: int | None = None) -> tuple[str, bool]:
    """Cuts a text down to one model call by keeping its start and end. Only for places that cannot read in
    parts (the tournament, where each advocate needs the whole CV at once). Extraction reads CVs in chunks."""
    limit = limit or get_settings().llm_max_cv_chars
    if len(markdown) <= limit:
        return markdown, False
    head, tail = int(limit * 0.7), int(limit * 0.3)
    return markdown[:head] + "\n[... middle of the CV omitted for length ...]\n" + markdown[-tail:], True


def call_llm(markdown: str, params: list, part: tuple[int, int] | None = None) -> dict:
    listing = "\n".join(f"- {p.name}: {p.description}" + (f" ({p.extraction_hint})" if p.extraction_hint else "")
                        for p in params)
    where = (f"This is part {part[0] + 1} of {part[1]} of a long CV. Extract only what THIS part states; "
             "use null for anything that is not in this part.\n\n") if part and part[1] > 1 else ""
    # the CV comes first and the (short) list of details last: the next group of details over the same CV then
    # shares the whole CV prefix in the server's prompt cache
    return complete_json(SYSTEM, f"{where}CV:\n{markdown}\n\nDetails to extract:\n{listing}", _schema(params), "extract")


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def refined_identity(values: dict[str, object]) -> dict:
    """Name, email and phone as the details step read them (keyed by lower-case detail name). The first pass of the
    reader only guesses (first line, first address); a value the model found with a verified quote is better.
    Anything that does not look right is left out, so a bad read never overwrites a good guess."""
    out: dict = {}
    name = values.get("full name")
    if isinstance(name, str) and 3 <= len(name.strip()) <= 80 and not re.search(r"[0-9@/\\]", name) and len(name.split()) <= 6:
        out["name"] = " ".join(name.split())
    email = values.get("email")
    if isinstance(email, str) and EMAIL.match(email.strip()):
        out["email"] = email.strip()
    phone = values.get("phone")
    if isinstance(phone, str) and len(re.sub(r"\D", "", phone)) >= 8:
        out["phone"] = phone.strip()
    return out


def lens_groups(session, actor, lens) -> list[list]:
    """The frozen lens's parameter versions, in extraction groups of at most N."""
    s = lambda t: service_for(t, session, actor)
    groups: dict[int, list] = {}
    for link in sorted(s("lens_parameter").list(lens_version_id=lens.id), key=lambda x: x.group_no):
        groups.setdefault(link.group_no, []).append(s("parameter_version").get(link.parameter_version_id))
    return list(groups.values())


def latest_document(session, actor, app):
    s = lambda t: service_for(t, session, actor)
    return s("document_version").latest(s("document").list(candidate_id=app.candidate_id)[0].id)


def extract_application(session, actor, run_id, lens, groups, app) -> str:
    """Returns 'skipped' | 'done' | 'flagged'. A CV too long for one call is read in chunks and the findings are
    merged, so no part of it is left unread. One bad call flags that part; it never stops the batch."""
    s = lambda t: service_for(t, session, actor)
    dv = latest_document(session, actor, app)
    item = begin(session, actor, run_id, app.id, hashlib.sha256(f"{lens.id}:{dv.file_hash}".encode()).hexdigest())
    if item is None:
        return "skipped"
    cfg = get_settings()
    norm_cv, flagged = _norm(dv.markdown), 0
    chunks = split_chunks(dv.markdown, cfg.llm_max_cv_chars, cfg.chunk_overlap_chars)
    params_all = [p for g in groups for p in g]
    found: dict = {p.id: [] for p in params_all}           # parameter version id -> what each chunk found
    rejected: set = set()                                  # claimed without a verifiable quote: flagged, not stored
    for i, chunk in enumerate(chunks):
        for params in groups:
            try:
                out = call_llm(chunk, params, (i, len(chunks)))
            except Exception as e:  # noqa: BLE001  isolate failures per part
                s("flag").create(run_item_id=item.id, reason=f"could not read these details in {part_label(i, len(chunks))}: {e}"[:300])
                flagged += 1
                continue
            for p in params:
                v, q = out[p.name]["value"], out[p.name]["quote"]
                if v is None or v == []:
                    continue
                if not (q and _norm(q) in norm_cv):
                    s("flag").create(run_item_id=item.id, parameter_version_id=p.id,
                                     reason=f"quote not found in the CV ({q!r}) in {part_label(i, len(chunks))}")
                    flagged += 1
                    rejected.add(p.id)
                    continue
                found[p.id].append(Found(i, v, q))
    for p in params_all:
        if not found[p.id]:
            if p.id in rejected:
                continue
            s("result").create(run_item_id=item.id, parameter_version_id=p.id, document_version_id=dv.id,   # not stated anywhere
                               kind="value", value=JSON.NULL, evidence_quote=None, inputs_hash=item.inputs_hash)
            continue
        value, quote, note = merge(p.type, found[p.id])
        if note:
            s("flag").create(run_item_id=item.id, parameter_version_id=p.id, reason=note)
            flagged += 1
        s("result").create(run_item_id=item.id, parameter_version_id=p.id, document_version_id=dv.id, kind="value",
                           value=value, evidence_quote=quote, inputs_hash=item.inputs_hash)
    known = {p.name.casefold(): merge(p.type, found[p.id])[0] for p in params_all if found[p.id]}
    better = refined_identity(known)
    cv = s("candidate_version").latest(app.candidate_id)
    if better and any(getattr(cv, k, None) != v for k, v in better.items()):
        s("candidate_version").create(app.candidate_id, **{"name": cv.name, "email": cv.email, "phone": cv.phone, **better})
    finish(session, actor, item, bool(flagged))
    return "flagged" if flagged else "done"
