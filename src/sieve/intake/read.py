"""Step 1 - Read: one source file -> Candidate / Document / Application with Markdown content."""
import hashlib
import re

from sieve.intake.formats import to_markdown
from sieve.intake.source import SourceFile
from sieve.services import service_for

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{8,}\d")


def identity(markdown: str) -> tuple[str | None, str | None]:
    """Cheap heuristic: first line is the name, first address is the email. Refined by the details step."""
    lines = [ln.strip() for ln in markdown.splitlines() if ln.strip()]
    m = EMAIL.search(markdown)
    return (lines[0][:120] if lines else None), (m.group(0).lower() if m else None)


def phone_of(markdown: str) -> str | None:
    """Digits of the first phone-looking number (last 10 digits, so +91 / 0 prefixes compare equal)."""
    for m in PHONE.finditer(markdown):
        digits = re.sub(r"\D", "", m.group(0))
        if 10 <= len(digits) <= 15:
            return digits[-10:]
    return None


def read_one(session, actor, role_id, batch_id, f: SourceFile, data: bytes) -> tuple[object, str]:
    """Returns (application, how) where how is 'read' | 'ocr' | 'known'. Same bytes are never re-read."""
    s = lambda t: service_for(t, session, actor)
    digest = hashlib.sha256(data).hexdigest()
    known = s("document_version").list(file_hash=digest)
    if known:
        candidate_id, how = s("document").get(known[0].document_id).candidate_id, "known"
        if not s("candidate").get(candidate_id).current_version:   # read before names were stored
            name, email = identity(known[0].markdown or "")
            s("candidate_version").create(candidate_id, name=name, email=email)
    else:
        md, method = to_markdown(f.name, data)
        name, email = identity(md)
        cand = s("candidate").create()
        s("candidate_version").create(cand.id, name=name, email=email, phone=phone_of(md))
        doc = s("document").create(candidate_id=cand.id)
        s("document_version").create(doc.id, batch_id=batch_id, filepath=f.ref, file_hash=digest, markdown=md)
        candidate_id, how = cand.id, "ocr" if method == "ocr" else "read"
    app = (s("application").list(candidate_id=candidate_id, role_id=role_id)
           or [s("application").create(candidate_id=candidate_id, role_id=role_id)])[0]
    return app, how
