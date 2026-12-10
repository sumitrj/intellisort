"""Create a position through the API, freeze its criteria, and read one folder of CVs.
usage: uv run python scripts/setup_position.py "<title>" "<folder or path>" """
import sys

import httpx

B = "http://127.0.0.1:8100"
title, address = sys.argv[1], sys.argv[2]
c = httpx.Client(timeout=120)
jd = ("IT Information Security Manager. Lead the security programme for the organisation: own security operations, "
      "risk and compliance, incident response and cloud security. 8+ years in information security including team "
      "leadership; certifications such as CISSP, CISM or CISA preferred.")
rid = c.post(f"{B}/positions", json={"title": title, "jd": jd}).json()["role"]["id"]
params = [
    ("years_experience", "Years of experience", "Total years of professional experience", "number"),
    ("current_employer", "Current employer", "Most recent or present employer", "text"),
    ("certifications", "Certifications", "Security certifications held (CISSP, CISM, CISA, CEH, ...)", "list"),
    ("security_frameworks", "Security frameworks", "Frameworks and standards worked with (ISO 27001, NIST, PCI-DSS, ...)", "list"),
    ("leadership", "Team leadership", "Size or scope of teams led, if stated", "text"),
]
c.put(f"{B}/positions/{rid}/parameters", json=[{"key": k, "name": n, "description": d, "type": t, "extraction_hint": None}
                                              for k, n, d, t in params]).raise_for_status()
c.put(f"{B}/positions/{rid}/message-prompt",
      json={"template": "Write a short, warm email to {name} about the Information Security Manager role."}).raise_for_status()
c.post(f"{B}/positions/{rid}/freeze").raise_for_status()
print("position", rid)
print(c.post(f"{B}/positions/{rid}/intake", json={"address": address}).json()["state"], "reading", address)
