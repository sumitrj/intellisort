"""MCP server for chatbots: ask about candidates, comparisons, funnels, groups and charts. Read-only, no model calls.

Run:  python -m sieve.mcp_server                      (streamable HTTP on MCP_HOST:MCP_PORT, path /mcp)
      python -m sieve.mcp_server --transport stdio    (for desktop clients)
Open WebUI: Admin > Settings > External Tools > Add > type "MCP (Streamable HTTP)", URL http://<host>:8120/mcp
            (older builds: `uvx mcpo --port 8130 -- python -m sieve.mcp_server --transport stdio`, then add the OpenAPI URL)."""
import argparse
import json
import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from sieve.mcp_server import logic
from sieve.mcp_server.data import Store

HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MCP_PORT", "8120"))
KEY = os.environ.get("MCP_API_KEY", "")
ALLOWED = ["127.0.0.1:*", "localhost:*", "host.docker.internal:*", *[h for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h]]

INSTRUCTIONS = (
    "Questions about job candidates and how they compare. All data comes from a CV screening pipeline: extracted CV details (title, employer, "
    "previous companies, education, skills, certifications, location, years), a semantic map of CV text with clusters, and a head-to-head tournament "
    "judged on weighted categories (each candidate has a 0-10 profile per category). Start with describe_data to see the filters, groups and "
    "categories. Use search_candidates to find people, get_candidate for one person, compare_candidates for 2-6 people (it returns the reasons a "
    "candidate ranks above another, even if they never met), leaderboard/competition_objective for results, funnel_analysis for stage drop-offs, "
    "aggregate/crosstab for grouped or metadata analysis, chart for visuals (each chart comes as SVG, Mermaid, Vega-Lite and ASCII: show the SVG "
    "or Mermaid block to the user), semantic_subgroups/almost_the_same/similar_candidates for groupings. The tools never call a model; numbers "
    "are exact, so quote them rather than estimating. Parameters named position and tournament are optional (defaults: the only position, the "
    "largest finished tournament).")

store = Store()
mcp = FastMCP("intellisort-candidates", instructions=INSTRUCTIONS, host=HOST, port=PORT, stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=ALLOWED, allowed_origins=["*"]))


MAX_CHARS = int(os.environ.get("MCP_MAX_CHARS", "40000"))


def _j(obj) -> str:
    """Compact JSON text: roughly half the tokens of indented JSON, and what every chat front end reads. Cut with a note when huge."""
    out = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + f'... [output cut at {MAX_CHARS} characters: ask for fewer rows, a filter, or a smaller limit]'
    return out


def snap(position: str | None, tournament: str | None = None):
    return store.snapshot(position, tournament)


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "positions": len(store.positions())})


@mcp.tool()
def describe_data(position: str | None = None) -> str:
    """What can be asked: the filters, group_by options, metrics, judged categories, clusters and performance profile types for a position. Call this first."""
    return _j(logic.describe(snap(position)))


@mcp.tool()
def list_positions() -> str:
    """All positions (jobs being screened) with their ids."""
    return _j([{"id": p["id"], "title": p["title"], "created": p["created_at"]} for p in store.positions()])


@mcp.tool()
def search_candidates(position: str | None = None, query: str | None = None, cluster: str | None = None, grade: str | None = None, fit_tier: str | None = None,
                      certification: str | None = None, framework: str | None = None, skill: str | None = None, employer: str | None = None,
                      previous_company: str | None = None, education: str | None = None, location: str | None = None, signature: str | None = None,
                      min_years: float | None = None, max_years: float | None = None, top: int | None = None, scores: str | None = None,
                      sort: str = "place", limit: int = 25, offset: int = 0) -> str:
    """Find candidates. Filters combine with AND. query = words that must all appear anywhere (name, title, employer, skills, certifications, education, location).
    grade = A+,A,B,C,D,E. certification/framework/skill/previous_company/education take comma lists (any match). top = tournament place at most N.
    scores = category rules on 0-10 averages, e.g. 'Security Leadership>=8, Risk<6'. sort = place|rating|years|name|fit|score:<category>."""
    return _j(logic.search(snap(position), sort, limit, offset, query=query, cluster=cluster, grade=grade, fit_tier=fit_tier, certification=certification,
                        framework=framework, skill=skill, employer=employer, previous_company=previous_company, education=education, location=location,
                        signature=signature, min_years=min_years, max_years=max_years, top=top, scores=scores))


@mcp.tool()
def get_candidate(candidate: str, position: str | None = None) -> str:
    """Everything about one candidate (name, id, or email): contact, career, education, skills, certifications, evidence quotes from the CV, cluster, tournament
    place and grade, per-category performance profile, and every duel they played with opponent, scores and the judges' summary."""
    return _j(logic.candidate(store, snap(position), candidate))


@mcp.tool()
def compare_candidates(candidates: str, position: str | None = None, reasons: bool = True) -> str:
    """Compare 2 to 6 candidates (names or ids, separated by commas or semicolons). Returns a side-by-side table, the category profile of each, and for each
    pair WHY one ranks above the other: the direct duel with scores and the judges' reasons if they met, otherwise an evidence-based estimate from each one's
    own duels (category averages and judge quotes) with the rating model's odds. Includes an SVG radar chart."""
    refs = [x.strip() for x in candidates.replace(";", ",").split(",") if x.strip()]
    return _j(logic.compare(store, snap(position), refs, reasons))


@mcp.tool()
def leaderboard(position: str | None = None, tournament: str | None = None, limit: int = 20, group_by: str = "none") -> str:
    """The graded leaderboard of a tournament with its objective. group_by = none | grade | cluster."""
    return _j(logic.leaderboard(snap(position, tournament), limit, group_by))


@mcp.tool()
def competition_objective(position: str | None = None, tournament: str | None = None) -> str:
    """What the competition was for: the selection criteria text, the weighted categories, how a duel is decided, counts, and the list of tournament runs."""
    return _j(logic.objective(snap(position, tournament)))


@mcp.tool()
def funnel_analysis(position: str | None = None, tournament: str | None = None) -> str:
    """Funnel from files found, through reading, extraction, checks and fit, into the tournament and each knockout stage to the champion, with counts,
    % of previous step and drop-offs, as ASCII, Mermaid and SVG charts."""
    return _j(logic.funnel(snap(position, tournament)))


@mcp.tool()
def aggregate(group_by: str, metric: str = "count", position: str | None = None, tournament: str | None = None, limit: int = 15, min_count: int = 1,
              subgroup_k: int = 6, query: str | None = None, cluster: str | None = None, grade: str | None = None, fit_tier: str | None = None,
              certification: str | None = None, skill: str | None = None, employer: str | None = None, location: str | None = None,
              min_years: float | None = None, max_years: float | None = None, top: int | None = None, scores: str | None = None) -> str:
    """Grouped metadata analysis. group_by = cluster|grade|fit_tier|signature|certification|framework|skill|employer|previous_company|location|years_band|
    education_level|exit_stage|subgroup. Each group reports count, share, avg_years, avg_rating, win_rate, top16, best_place, coverage, and the average of
    every judged category (avg_<category>). metric picks the sort/chart value. Filters as in search_candidates. Includes ASCII, Mermaid, Vega-Lite and SVG charts."""
    return _j(logic.aggregate(snap(position, tournament), group_by, metric, limit, min_count, subgroup_k, query=query, cluster=cluster, grade=grade, fit_tier=fit_tier,
                           certification=certification, skill=skill, employer=employer, location=location, min_years=min_years, max_years=max_years, top=top, scores=scores))


@mcp.tool()
def crosstab(rows_by: str, columns_by: str, position: str | None = None, limit: int = 10, query: str | None = None, grade: str | None = None,
             fit_tier: str | None = None, cluster: str | None = None, top: int | None = None, min_years: float | None = None, max_years: float | None = None) -> str:
    """A count matrix of two groupings, e.g. rows_by=certification, columns_by=grade. Same group_by names as aggregate."""
    return _j(logic.crosstab(snap(position), rows_by, columns_by, limit, query=query, grade=grade, fit_tier=fit_tier, cluster=cluster, top=top, min_years=min_years, max_years=max_years))


@mcp.tool()
def chart(kind: str = "bar", group_by: str = "cluster", metric: str = "count", color_by: str = "cluster", position: str | None = None, limit: int = 12,
          query: str | None = None, grade: str | None = None, cluster: str | None = None, top: int | None = None, min_years: float | None = None,
          max_years: float | None = None) -> str:
    """A visual. kind=bar: metric by group_by (see aggregate). kind=scatter: the semantic map of CV text, coloured by color_by (cluster, grade, signature,
    years_band...). Returns svg (self-contained), vega_lite, mermaid (bar) and ascii (bar). Show the svg or mermaid text to the user."""
    return _j(logic.chart(snap(position), kind, group_by, metric, color_by, limit, query=query, grade=grade, cluster=cluster, top=top, min_years=min_years, max_years=max_years))


@mcp.tool()
def similar_candidates(candidate: str, n: int = 8, position: str | None = None, score_weight: float = 1.0) -> str:
    """Candidates most like this one: nearby on the semantic map of CV text, plus alike performance profile, years, certifications and skills (score_weight 0 = CV text only)."""
    return _j(logic.similar(snap(position), candidate, n, score_weight))


@mcp.tool()
def semantic_subgroups(k: int = 6, position: str | None = None) -> str:
    """Split the pool into k subgroups by CV text position AND performance profile AND extracted scores, each named by its distinctive skills and where its
    category profile is above or below the pool, with per-group metrics and top examples."""
    return _j(logic.subgroups(snap(position), k))


@mcp.tool()
def almost_the_same(rating_gap: float = 20, profile_apart: float = 1.0, position: str | None = None, tournament: str | None = None) -> str:
    """Lists of candidates who are close to a toss-up: neighbours in the rating order within rating_gap points whose category scores differ by at most
    profile_apart on average. For each list: members, rating range, and how often the top one would beat the bottom one."""
    return _j(logic.near_equal(snap(position, tournament), rating_gap, profile_apart))


@mcp.tool()
def data_quality(position: str | None = None) -> str:
    """How complete the extracted data is (coverage per field), extraction progress, junk-looking names, and the tournament's consistency checks."""
    return _j(logic.quality(store, snap(position)))


@mcp.tool()
def refresh_cache() -> str:
    """Drop cached data so the next question sees the newest pipeline results."""
    store.clear()
    return "cache cleared"


def _guarded(app):
    """Optional shared-secret: if MCP_API_KEY is set, every request except /health must carry 'Authorization: Bearer <key>'."""
    async def asgi(scope, receive, send):
        if KEY and scope["type"] == "http" and scope["path"] != "/health":
            auth = dict(scope["headers"]).get(b"authorization", b"").decode()
            if auth != f"Bearer {KEY}":
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await app(scope, receive, send)
    return asgi


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", choices=["http", "stdio"], default=os.environ.get("MCP_TRANSPORT", "http"))
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    if a.transport == "stdio":
        mcp.run("stdio")
        return
    import uvicorn
    uvicorn.run(_guarded(mcp.streamable_http_app()), host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
