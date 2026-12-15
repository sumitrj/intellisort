# AGENTS.md: IntelliSort

IntelliSort screens CVs for a position: it reads them, extracts standard details with evidence quotes, ranks candidates by head-to-head
tournaments judged by a local model, and lets people (and chatbots, over MCP) search, compare and explain the results.

## Layout
- `src/sieve/` Python package (import name stays `sieve`): `intake/` read + extract + check CVs, `positions/` jobs and frozen criteria,
  `ranking/` rule-based fit, `mapping/` semantic map and clusters, `tournament/` duels, standings (Bradley-Terry), `schedule.py` (match scheduling: neighbour rounds that prove a sorted list), exports, `mcp_server/` read-only MCP tools.
- `web/` React + Vite app (hash routes `#/p/<position>/<tab>`: Candidates, Groups, Screening, Results, Criteria). Served by nginx on :8200, proxies `/api`.
- `ocr/` PaddleOCR service. `db/` schema. `docs/mcp.md` MCP setup. `scripts/` ops helpers (`monitor.py` live dashboard). `tests/` pytest.
- Compose services: `db` (pgvector), `ocr`, `api` (:8100), `web` (:8200), `mcp` (:8120). The model server (llama.cpp, :8080) runs on the host.

## Commands
- Tests: `.venv/bin/python -m pytest tests -q` (needs the db container). Lint: `.venv/bin/ruff check src tests`. Web types: `cd web && npx tsc --noEmit`.
- Deploy a change: `docker compose up -d --build --no-deps api web mcp`. Rebuilding `api` stops a running tournament or intake; restart it
  (finished duels and extracted CVs are reused).
- Dependencies: `uv add <pkg>` (the Dockerfile installs from `uv.lock` with `--frozen`).

## Rules for changes
- Never commit CVs or personal data: `data/`, `.env` and exports are git-ignored. Keep candidate names and contact details out of logs and test fixtures.
- A tournament duel is two judge calls (CV order swapped, scores averaged) plus a third on a tie. Match code is in `tournament/service.py` and `engine.py`; keep prompts compact.
- Extraction quotes must be found verbatim in the CV; values without a verified quote are flagged, not stored.
- The MCP server must stay read-only and must never call a model.
- Criteria must be about the job, not the person (see `PROTECTED` in `tournament/service.py`).
- Commits: author only the repo owner; do not add co-author trailers.
