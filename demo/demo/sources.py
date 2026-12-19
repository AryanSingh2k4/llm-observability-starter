"""Small allowlist of read-only MCP operations for the operations assistant."""
import asyncio
import hashlib
import json
import math
import os
import re
from time import perf_counter

import httpx
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from opentelemetry import trace

from . import observe as obs

REPO = os.getenv("GITHUB_REPO", "grafanamumbai/llm-observability-starter")
OWNER, NAME = REPO.split("/")
SERVERS = {"library":"http://library:8100/mcp", "grafana":"http://grafana-mcp:8001/mcp",
           "github":"https://api.githubcopilot.com/mcp/"}
OPERATIONS = {
    "traffic": ("grafana", "query_prometheus", dict(datasourceUid="prometheus", queryType="instant",
        expr='sum by (route) (increase(ai_requests_total{service_name="ops-assistant"}[30m]))')),
    "errors": ("grafana", "query_prometheus", dict(datasourceUid="prometheus", queryType="instant",
        expr='sum by (route) (increase(ai_error_total{service_name="ops-assistant"}[30m]))')),
    "logs": ("grafana", "query_loki_logs", dict(datasourceUid="loki",
        logql='{service_name="ops-assistant"}', limit=6)),
    "traces": ("grafana", "search_tempo_traces", dict(datasourceUid="tempo",
        query='{ resource.service.name = "ops-assistant" }', limit=5)),
    "issues": ("github", "list_issues", dict(owner=OWNER, repo=NAME, state="OPEN", perPage=5)),
    "commits": ("github", "list_commits", dict(owner=OWNER, repo=NAME, perPage=5)),
    "library": ("library", "passages", {}),
}


def operation(action, token):
    if action in ("commits","issues") and not token:
        return "library", "public_activity", {"feed":action}
    return OPERATIONS[action]


async def mcp_call(action, token=""):
    host, name, args = operation(action, token)
    headers = {}
    if host == "github":
        headers = {"Authorization":"Bearer " + token, "X-MCP-Readonly":"true"}

    if host != "github":
        obs.propagation.inject(headers)
    async with httpx.AsyncClient(headers=headers, timeout=18) as client:
        async with streamable_http_client(SERVERS[host], http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, args)
    if result.isError:
        raise ValueError("MCP operation failed")
    data = result.structuredContent
    if not data:
        data = json.loads(result.content[0].text)
    if isinstance(data, dict):
        for key in ("result","data","traces","issues","commits"):
            if key in data:
                data = data[key]
                break
    if host == "github":
        # Exclude arbitrary bodies, author identities and comments.
        return [{"number":r.get("number"), "title":r.get("title") or r.get("commit",{}).get("message","")[:180],
                 "sha":r.get("sha"), "url":r.get("html_url")} for r in data[:5]]
    return data


async def fetch(action, token=""):
    host, tool, _ = operation(action, token)
    with obs.stage("execute_tool " + tool, trace.SpanKind.CLIENT) as span:
        span.set_attributes({"gen_ai.operation.name":"execute_tool", "gen_ai.tool.name":tool,
                             "server.address":host})
        try:
            return await asyncio.wait_for(mcp_call(action, token), timeout=25)
        except HTTPException:
            raise
        except Exception:
            span.set_status(trace.StatusCode.ERROR)
            raise HTTPException(502, f"{host} MCP could not complete {tool}. Check connectivity and permissions.") from None


def lexical(question, docs):
    terms = set(re.findall(r"[a-z0-9]{3,}", question.lower())) - {"how","the","and","what","are","can","for"}
    def score(doc):
        return len(terms.intersection(re.findall(r"\w+",doc["text"].lower())))
    return [doc for doc in sorted(docs,key=score,reverse=True) if score(doc)][:4]


def unit(vector):
    length = math.sqrt(sum(x*x for x in vector)) or 1
    return [x/length for x in vector]


_cache = {}


async def retrieve(question, client, embedding, stats):
    start = perf_counter()
    with obs.stage("retrieve project guides") as span:
        docs = await fetch("library")
        if not docs:
            raise HTTPException(503, "Project library is empty.")
        digest = hashlib.sha256(json.dumps(docs).encode()).hexdigest()
        key = (embedding, digest)
        cached = _cache.get(key)
        inputs = [question] + ([] if cached else [doc["text"] for doc in docs])
        with obs.stage("embeddings " + embedding, trace.SpanKind.CLIENT) as model:
            model.set_attributes({"gen_ai.operation.name":"embeddings","gen_ai.request.model":embedding,
                                  "gen_ai.provider.name":"openai"})
            r = await client.post("embeddings",json={"model":embedding,"input":inputs})
            r.raise_for_status()
            body = r.json()
            stats["embedding_tokens"] = body["usage"]["total_tokens"]
            model.set_attribute("gen_ai.usage.input_tokens",stats["embedding_tokens"])
        vectors = [unit(row["embedding"]) for row in sorted(body["data"],key=lambda row:row["index"])]
        if len(vectors) != len(inputs):
            raise HTTPException(502,"Embedding response was incomplete.")
        if len(inputs)>1:
            if len(_cache)>=4:
                _cache.clear()
            cached = _cache[key] = vectors[1:]
        scores = [sum(x*y for x,y in zip(vectors[0],vec)) for vec in cached]
        top = sorted(range(len(scores)),key=scores.__getitem__,reverse=True)[:4]
        stats.update(retrieval=(perf_counter()-start)*1000,poor=int(scores[top[0]] < 0.2))
        span.set_attributes({"gen_ai.operation.name":"retrieval","retrieval.top_score":scores[top[0]],"documents":len(top)})
        return [docs[i] for i in top]
