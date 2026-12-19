# Relay setup and contributor guide

Relay is a local, single-user operations assistant. Agent mode selects tools and can change GitHub files, create branches and open pull requests automatically with a saved token.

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
4. Choose **Agent** and ask “Check recent commits and compare requests with errors over the last 30 minutes. Cite your sources.” The model can make up to nine tool calls. If a source fails, verify it separately using its source button.
5. Open **Grafana Explore** or the trace link in an answer. Allow several seconds for export. In Prometheus try `sum by (route) (increase(ai_requests_total{service_name="ops-assistant"}[30m]))`. In Loki use `{service_name="ops-assistant"}`. In Tempo use `{ resource.service.name = "ops-assistant" }`. Direct reads use `relay_inspections_total` separately from model requests.

## Services and data flow

| Component | Purpose |
| --- | --- |
| `assistant` | FastAPI on localhost 8080 serves the web UI and routes model requests. |
| `library` | Internal MCP server reads the project README, this guide, the instrumentation notes and the demo guide. It also reads public GitHub activity. |
| `grafana-mcp` | Official Grafana MCP container. Relay uses read-only tools for dashboards, alerts, metrics, logs and traces. |
| `otel-lgtm` | Grafana on localhost 3000 includes the Relay MCP dashboard. |
| GitHub MCP | With a GitHub token Relay contacts the hosted GitHub MCP service for recent commits and issues. Without one the library uses public GitHub REST summaries. |

The public upstream starter is the default evidence repository. To inspect the team's fork, create an ignored `.env` at the repository root containing `GITHUB_REPO=AryanSingh2k4/llm-observability-starter`, then run the startup command again. Private repository access needs a GitHub token with read permissions for contents and issues. Grant access only to the intended repository. Use Connect GitHub to select the repository and verify access.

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
uv run --frozen python -m pytest -q demo/tests/test_relay.py demo/tests/test_github_auth.py demo/tests/test_mcp_status.py demo/tests/test_agent_tools.py
```

- Edit the UI in `demo/demo/web/`. The backend in `demo/demo/live.py` handles direct answers at `/ask`, semantic retrieval at `/rag` and model-selected tools at `/agent`. Each question is independent.
- Define tool permissions in `demo/demo/agent_tools.py`. Test new tools against simulated responses before enabling them.
- Rebuild after code changes. If tools fail, check `docker compose -f compose.relay.yaml logs --tail 40 assistant library grafana-mcp`. A 401 can mean an invalid key. A 429 can indicate quota or provider limits. An empty activity view may reflect a quiet time range.
- Stop with `docker compose -f compose.relay.yaml down`. Named credential volumes persist. Removing the volumes deletes local credentials.

## Connect GitHub

Open **Connect GitHub** and enter the target repository, for example `AryanSingh2k4/llm-observability-starter`. The public fallback uses the deployment default until authentication succeeds. For private access choose **Fine-grained token**, select only that repository on GitHub and grant Contents and Issues read access. Paste the token only into Relay. If your organization requires approval, wait for that before connecting.

For public projects, a team maintainer can [register an OAuth app](https://github.com/settings/applications/new) with homepage and callback `http://localhost:8080/` and enable Device Flow. Supply its public client ID in Relay or set `GITHUB_CLIENT_ID` on the assistant. Never provide a client secret. Click **Continue with GitHub**, then **Open GitHub**, verify the app name and enter the displayed device code yourself. Relay requests read:user and waits for approval. Keep the dialog open until verification completes.

Relay checks github.com identity via api.github.com/user and verifies list_commits and list_issues through https://api.githubcopilot.com/mcp/ before saving. The connection test only checks reads. The token is encrypted in the local Docker volumes using the same storage as the OpenAI key. Any user of this local Relay instance can use the connection. Agent mode may share repository evidence with OpenAI. Only connect repositories you are allowed to share. Test connection rechecks both tools. Disconnect removes local credentials. Revoke the OAuth grant or delete the token on GitHub to invalidate it there. Environment credentials must be removed separately. To change repository or renew an expired credential, disconnect and reconnect.

## MCP activity

Open **MCP servers** in [Relay](http://localhost:8080) for connection status and tool names. Discovery runs every minute or on refresh. It lists tools without executing them. **Catalog** counts tools advertised by the server. **Available** counts the subset Relay can use. Sign in to GitHub to discover its catalog. Before sign-in, public activity uses the library server.

[Relay MCP in Grafana](http://localhost:3000/d/relay-mcp/relay-mcp) shows current inventory and usage over the selected time range. Calls by tool includes direct reads. Prompt tool calls excludes direct reads. Prometheus estimates these totals from counter changes.

For an exact sequence, follow **View this prompt in Grafana** under a response that used tools. Allow a few seconds for export. The trace ID filters history only. Each new request records the route, ordered server and tool names, durations and outcomes without prompt text or tool payloads. Choose **All prompts** to clear the filter. Earlier requests have no recorded tool sequence.

## Automatic GitHub changes

In Agent mode, try “Inspect OWNER/graphana-test and save a README.md on main based on its files.” Use the actual owner and branch. For your own repositories the short name also works. The token must cover that repository. Allow Contents write for files and branches, or Pull requests write to open a PR. A successful connection only verifies reads.

Agent mode executes one requested change per prompt with the saved token. No approval dialog appears. Scope your token to the intended repository and keep Relay on a trusted computer. GitHub actions can trigger workflows. Relay reads the file back and compares its bytes, checks the branch commit, or checks the open pull request against the request. Writes are never automatically retried. If verification is inconclusive, check GitHub before trying again.

Under **MCP servers → Manage agent tools**, switches persist locally across restarts. They apply to Agent mode. Guide search and direct inspection remain separate. New unreviewed tool names are excluded. Agent results, including source code and logs, may go to OpenAI. Use a limited token, connect only approved projects and keep Relay on a trusted single-user computer.

Grafana shows **What Relay did** for reads and **GitHub changes** for execution and verification results. Both share a trace ID. No file contents, or tokens are included in these events.
