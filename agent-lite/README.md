# agent-lite

The lean LangGraph + MCP rewrite of the Tour Agent. Same product surface
as `agent-api/` (gather → search → present → book) but with ~80% less
code: the HTTP layer, SSE broker, custom MCP client, LLM provider
plumbing, and intent store are all replaced by `langgraph dev` +
`langchain-mcp-adapters` + `init_chat_model`.

## Boot

```sh
# inside docker-compose
docker compose up -d agent-lite

# locally
uv sync
langgraph dev --host 127.0.0.1 --port 8100
```

The CLI exposes the [Agent Protocol](https://github.com/langchain-ai/agent-protocol)
endpoints — notably `POST /threads`, `POST /runs/stream` (SSE),
`GET /runs/{id}/stream` (SSE rejoin), `GET /threads/{id}/history`.

## Env

- `OPENAI_API_KEY` — required for the OpenAI model.
- `AGENT_LITE_MODEL` — default `openai:gpt-4o-mini`.
- `CATALOG_MCP_URL` — default `http://travel-catalog-mcp:8002/mcp`.

## What this contains

- `src/agent_lite/graph.py` — the entire agent. One `make_graph()`
  factory that loads catalog tools via MCP and binds them to the model.
- `langgraph.json` — points the CLI at `make_graph`.
- `pyproject.toml` — five runtime deps.

That's it.
