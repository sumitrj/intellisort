"""One joined, cached view of a position: candidates (CV details), fit ranking, semantic map, and a tournament's results.
Everything comes from the Sieve HTTP API; nothing here touches the database or a model."""
import os
import re
import threading
import time

import httpx

API_URL = os.environ.get("SIEVE_API_URL", "http://127.0.0.1:8100")
TTL = float(os.environ.get("MCP_CACHE_SECONDS", "45"))


class DataError(ValueError):
    """A problem the chatbot can fix by asking differently; the message says how."""


class Api:
    def __init__(self, base: str = API_URL, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=base, timeout=90, transport=transport)

    def get(self, path: str):
        r = self.http.get(path)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:200]
            raise DataError(f"Sieve API {path}: {detail}")
        return r.json()


def _list(v) -> list[str]:
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else ([str(v).strip()] if v else [])


def _items(v) -> list[str]:
    """A list of things the model sometimes returned as one comma-joined string: split it where the commas are not inside brackets."""
    out = []
    for item in _list(v):
        depth, cur = 0, ""
        for ch in item:
            depth += ch == "(" or ch == "["
            depth -= (ch == ")" or ch == "]") and depth > 0
            if ch in ",;" and depth == 0:
                out.append(cur.strip())
                cur = ""
            else:
                cur += ch
        out.append(cur.strip())
    return [x for x in out if len(x) > 1]


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def short(c: str) -> str:
    return re.sub(r"^Professional ", "", re.sub(r" (Expertise|and|&) .*$", "", c or ""))


def slug(c: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_")


class Snapshot:
    """Everything about one position at one moment."""

    def __init__(self, position: dict, rows: list[dict], cats: list[dict], tournament: dict | None, runs: list[dict], clusters: list[dict],
                 met: set[frozenset], intake: dict, tiers: dict, duplicates: dict, results: dict | None):
        self.position, self.rows, self.cats, self.tournament, self.runs = position, rows, cats, tournament, runs
        self.clusters, self.met, self.intake, self.tiers, self.duplicates, self.results = clusters, met, intake, tiers, duplicates, results
        self.by_id = {r["id"]: r for r in rows}
        self.cat_names = [c["name"] for c in cats]


class Store:
    def __init__(self, api: Api | None = None):
        self.api = api or Api()
        self._cache: dict = {}
        self._lock = threading.Lock()

    # ── resolving what the chatbot names ──
    def positions(self) -> list[dict]:
        return self._cached(("positions",), lambda: self.api.get("/positions"))

    def position(self, ref: str | None) -> dict:
        ps = self.positions()
        if not ps:
            raise DataError("There are no positions yet.")
        if not ref:
            return ps[0]
        t = ref.strip().lower()
        hit = [p for p in ps if p["id"] == ref or p["id"].startswith(t) or t in p["title"].lower()]
        if not hit:
            raise DataError(f"No position matches '{ref}'. Positions: " + "; ".join(p["title"] for p in ps))
        return hit[0]

    def _cached(self, key, make, ttl: float = TTL):
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1]
        val = make()
        with self._lock:
            self._cache[key] = (time.monotonic(), val)
        return val

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def snapshot(self, position: str | None = None, tournament: str | None = None) -> Snapshot:
        pos = self.position(position)
        return self._cached(("snap", pos["id"], tournament or ""), lambda: self._build(pos, tournament))

    # ── the join (the same one the web app does) ──
    def _build(self, pos: dict, tournament: str | None) -> Snapshot:
        a, rid = self.api, pos["id"]
        cand = a.get(f"/positions/{rid}/candidates")
        try:
            rank = a.get(f"/positions/{rid}/ranking")
        except DataError:
            rank = {"rows": []}
        try:
            mp = a.get(f"/positions/{rid}/map")
        except DataError:
            mp = {"points": [], "clusters": []}
        runs = a.get(f"/positions/{rid}/tournaments")
        real = [t for t in runs if t["status"] == "done" and t["entrants"] > 2]       # a two-person head-to-head is not the tournament
        chosen = None
        if tournament:
            chosen = next((t for t in runs if t["id"] == tournament or t["id"].startswith(tournament) or tournament.lower() in t["name"].lower()), None)
            if not chosen:
                raise DataError(f"No tournament matches '{tournament}'. Tournaments: " + "; ".join(f"{t['name']} ({t['id'][:8]})" for t in runs))
        elif real:
            chosen = max(real, key=lambda t: (t["entrants"], t["at"]))
        results = a.get(f"/tournaments/{chosen['id']}/results") if chosen else None
        try:
            intake = a.get(f"/positions/{rid}/intake")
        except DataError:
            intake = {}
        try:
            dups = a.get(f"/positions/{rid}/duplicates")
        except DataError:
            dups = {"open": [], "merged": []}

        key = {c["id"]: c["key"] for c in cand["columns"]}
        rk = {r["application_id"]: r for r in rank.get("rows", [])}
        pt = {p["application_id"]: p for p in mp.get("points", [])}
        cl = {c["id"]: c for c in mp.get("clusters", [])}
        gr = {r["application_id"]: r for r in (results or {}).get("rows", [])}
        rows = []
        for c in cand["rows"]:
            v = {key.get(k, k): x for k, x in c["values"].items()}
            def val(k, v=v):
                return (v.get(k) or {}).get("value")
            r, p, g = rk.get(c["application_id"]), pt.get(c["application_id"]), gr.get(c["application_id"])
            row = {
                "id": c["application_id"], "name": c["name"], "email": c["email"], "phone": val("phone") or "", "file": c["file"],
                "title": val("current_title") or "", "employer": val("current_employer") or "", "previous_companies": _list(val("previous_companies")),
                "education": _list(val("education")), "skills": _items(val("skills")), "certifications": _items(val("certifications")),
                "frameworks": _items(val("security_frameworks")), "location": val("location") or "", "linkedin": val("linkedin") or "",
                "years": _num(val("years_experience")), "leadership": val("leadership") or "",
                "fit_tier": (r or {}).get("tier", "unranked"), "fit_rank": (r or {}).get("rank"),
                "cluster": (cl.get((p or {}).get("cluster_id")) or {}).get("label", "Ungrouped"), "x": (p or {}).get("x"), "y": (p or {}).get("y"), "z": (p or {}).get("z") or 0.0,
                "grade": (g or {}).get("grade"), "place": (g or {}).get("place"), "result": (g or {}).get("result"), "wins": (g or {}).get("wins", 0),
                "losses": (g or {}).get("losses", 0), "rating": (g or {}).get("rating"), "rating_lo": (g or {}).get("rating_lo"), "rating_hi": (g or {}).get("rating_hi"),
                "exit_stage": (g or {}).get("exit_stage"), "profile": (g or {}).get("profile") or {},
                "extraction_flags": c["status"], "evidence": {k: x.get("quote") for k, x in v.items() if x.get("value") and x.get("quote")},
            }
            rows.append(row)
        cats = (results or {}).get("categories", [])
        _signatures(rows, [c["name"] for c in cats])
        met = {frozenset(m) for m in (results or {}).get("met", [])}
        tiers = {}
        for r in rank.get("rows", []):
            tiers[r["tier"]] = tiers.get(r["tier"], 0) + 1
        t = (results or {}).get("tournament")
        if t and chosen:
            t = {**t, "played": chosen["played"], "at": chosen["at"], "run_kind": chosen["kind"]}
        return Snapshot(pos, rows, cats, t, runs, mp.get("clusters", []), met, intake, tiers, dups, results)


def _signatures(rows: list[dict], cats: list[str]) -> None:
    """Performance profile type: which judged dimension a candidate is strongest in, read against the pool."""
    have = [r for r in rows if cats and all(c in r["profile"] for c in cats)]
    mean, sd = {}, {}
    for c in cats:
        v = [r["profile"][c] for r in have]
        mean[c] = sum(v) / (len(v) or 1)
        sd[c] = (sum((x - mean[c]) ** 2 for x in v) / (len(v) or 1)) ** 0.5 or 1.0
    for r in rows:
        r["signature"], r["pz"] = "Not rated", []
    for r in have:
        z = [(r["profile"][c] - mean[c]) / sd[c] for c in cats]
        hi, lo = max(z), min(z)
        r["pz"] = [round(x, 2) for x in z]
        r["signature"] = ("Strong across the board" if lo > 0.3 else "Below average across the board" if hi < -0.3 else "Balanced" if hi - lo < 0.9
                          else f"{short(cats[z.index(hi)])}-led")
