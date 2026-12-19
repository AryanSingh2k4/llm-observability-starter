# Relay setup and contributor guide

Relay is a single-user operations assistant for investigating a repository and its runtime. It runs locally and uses OpenAI for generation and semantic search. The application reads evidence and has no tools for writing files, changing infrastructure or modifying issues.

## Start and verify

Install Docker with Compose v2. On Windows, start Docker Desktop with Linux containers. From the repository root run the following commands.

```sh
docker compose -f compose.relay.yaml up -d --build
docker compose -f compose.relay.yaml ps
```

Open [Relay](http://localhost:8080) and [health status](http://localhost:8080/health). The health endpoint reports configured credentials as booleans. It does not check provider access. The first image download may take several minutes. Stop any existing stack using 8080 or 3000 first.

1. Type **trace MCP** and click **Search guides**. This searches mounted Markdown files locally without calling a model.
2. Open **Settings**, enter your own OpenAI key and click **Check available models**. The default chat model is `gpt-6-luna`. If unavailable, pick a model available to your account that supports the Responses API and function calling. Choose `text-embedding-3-small` or `text-embedding-ada-002` for retrieval. Click **Save settings**.
3. Choose **Guides** and ask “How can I follow a request from its logs to a trace?” Expand the numbered sources. The first request embeds the guides. Later requests reuse the in-memory index until content, model or container changes.
4. Choose **Agent** and ask “Check recent commits and compare requests with errors over the last 30 minutes. Cite your sources.” The model can make up to four distinct optional lookups. If a source fails, verify it separately using its source button.
5. Open **Grafana Explore** or the trace link in an answer. Allow several seconds for export. In Prometheus try `sum by (route) (increase(ai_requests_total{service_name="ops-assistant"}[30m]))`. In Loki use `{service_name="ops-assistant"}`. In Tempo use `{ resource.service.name = "ops-assistant" }`. Direct reads use `relay_inspections_total` separately from model requests.

## Services and data flow

| Component | Purpose |
| --- | --- |
| `assistant` | FastAPI on localhost 8080 serves the web UI and routes model requests. |
| `library` | Internal MCP server reads the project README, this guide, the instrumentation notes and the demo guide. It also reads public GitHub activity. |
| `grafana-mcp` | Official Grafana MCP container. Relay uses fixed read-only queries for traffic, errors, logs and traces. |
| `otel-lgtm` | Starter telemetry stack with Grafana on localhost 3000. Custom hackathon dashboards and alert rules are outside this branch. |
| GitHub MCP | With a GitHub token Relay contacts the hosted GitHub MCP service for recent commits and issues. Without one the library uses public GitHub REST summaries. |

The public upstream starter is the default evidence repository. To inspect the team's fork, create an ignored `.env` at the repository root containing `GITHUB_REPO=AryanSingh2k4/llm-observability-starter`, then run the startup command again. Private repository access needs a GitHub token with read permissions for contents and issues. Grant access only to the intended repository. The UI keeps GitHub tokens for the current tab only.

## Credentials and costs

- Save your own OpenAI key locally. The assistant encrypts it in the `relay-data` volume and keeps the encryption key in `relay-private`. **Remove saved key** deletes the saved credential. Anyone controlling Docker or both volumes can recover it. Anyone who can access the local app can use its configured key. Do not expose these services publicly.
- The saved key takes precedence over the optional `OPENAI_API_KEY` environment default. Removing a saved key leaves environment defaults active. Optional `GITHUB_TOKEN` and `OPENAI_MODEL` can also be set in the ignored `.env`. Never commit secrets, copy Docker volumes into the repository or share rendered Compose configuration containing secrets.
- OpenAI receives questions, guide text for embeddings, selected passages and any requested tool evidence. Check your permission to share repository and telemetry data. Provider charges can apply. Direct evidence buttons never call OpenAI.
- Optional estimates require `INPUT_USD_PER_MILLION`, `OUTPUT_USD_PER_MILLION` and `EMBED_USD_PER_MILLION` for the configured default chat model and `text-embedding-3-small`. Conversion uses ₹85 per USD. Missing rates omit cost. Citation checks are heuristics.

## Develop and test

Create a personal branch before making changes. Python 3.11+ and uv are sufficient for the tests. No provider credentials are required.

```sh
git switch -c feature/my-relay-change
uv sync --frozen
uv run --frozen python -m pytest -q demo/tests/test_relay.py
```

- Edit the UI in `demo/demo/web/`. The backend in `demo/demo/live.py` handles direct answers at `/ask`, semantic retrieval at `/rag` and model-selected tools at `/agent`. Each question is independent.
- Add read-only operations in `sources.py`, expose them explicitly in the agent allowlist and test their permissions. The model cannot choose a server URL. Keep questions, responses and secrets out of `observe.py`.
- Rebuild after code changes. If tools fail, check `docker compose -f compose.relay.yaml logs --tail 40 assistant library grafana-mcp`. A 401 can mean an invalid key. A 429 can indicate quota or provider limits. An empty activity view may reflect a quiet time range.
- Stop with `docker compose -f compose.relay.yaml down`. Named credential volumes persist. Removing the volumes deletes local credentials.
