# IntelliSort MCP server

Read-only tools that let a chatbot answer questions about candidates, comparisons, funnels, groups and charts. The server never calls a
model: it reads what the pipeline already stored (through the IntelliSort HTTP API), filters, joins, counts and returns plain data.

## Run

```bash
docker compose up -d --build mcp               # streamable HTTP on 127.0.0.1:8120/mcp
python -m sieve.mcp_server --transport stdio   # or stdio, for desktop clients
```

Settings (`.env`): `MCP_HOST`, `MCP_PORT`, `MCP_API_KEY` (if set, every request except `/health` needs `Authorization: Bearer <key>`),
`MCP_ALLOWED_HOSTS` (extra Host headers to accept, comma separated), `SIEVE_API_URL`, `MCP_CACHE_SECONDS`, `MCP_MAX_CHARS`.

## Open WebUI

Admin Panel > Settings > External Tools > **+** > Type **MCP (Streamable HTTP)** > URL `http://host.docker.internal:8120/mcp`
(set `MCP_HOST=0.0.0.0` and an `MCP_API_KEY`, and paste the key as the Bearer token). Builds without native MCP: run
`uvx mcpo --port 8130 -- python -m sieve.mcp_server --transport stdio` and add `http://localhost:8130` as an OpenAPI tool server.
The server is stateless and answers with plain JSON, which is what Open WebUI expects. Tip: give the model the system prompt
"Use the intellisort tools for any question about candidates. Quote numbers exactly. Show chart SVG or Mermaid blocks to the user."

## Tools

| Tool | Use |
|---|---|
| `describe_data` | filters, group_by names, metrics, judged categories, clusters (call first) |
| `list_positions` | jobs being screened |
| `search_candidates` | filter by text, cluster, grade, certification, skill, employer, years, category scores, place; sort and page |
| `get_candidate` | one person in full, with evidence quotes and every duel |
| `compare_candidates` | 2 to 6 people side by side, plus *why* one ranks above another (direct duel reasons, or an evidence-based estimate if they never met) and a radar chart |
| `leaderboard`, `competition_objective` | graded results; the criteria, categories and how a duel is decided |
| `funnel_analysis` | files, read, extracted, checked, fit, tournament stages, champion; drop-offs |
| `aggregate`, `crosstab` | grouped metadata analysis (certification, employer, location, years band, education level, profile type, subgroup...) |
| `chart` | bar or scatter (semantic map) as SVG, Mermaid, Vega-Lite and ASCII |
| `similar_candidates`, `semantic_subgroups`, `almost_the_same` | neighbours, richer groupings (text + performance profile + extracted scores), toss-up lists |
| `data_quality`, `refresh_cache` | field coverage, extraction progress, pipeline checks; drop cached data |

Example questions: "Funnel for the security manager role." "Compare Asha and Ben: why is one above the other?" "Average Technical score by
certification, as a chart." "Candidates with CISSP and Security Leadership >= 8 in Pune." "Who is almost the same as the winner?"
