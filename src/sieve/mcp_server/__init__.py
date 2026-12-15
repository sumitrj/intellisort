"""Read-only MCP server over the Sieve data: candidates, rankings, tournaments, comparisons, groups, funnels, charts.

No model is ever called here. Every tool reads what the pipeline already stored (through the Sieve HTTP API), joins it,
filters, aggregates and returns plain data for the chatbot to talk about. See server.py for the tools."""
