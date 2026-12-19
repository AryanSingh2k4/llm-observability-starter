import json
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from demo import mcp_status, live, sources, observe as obs


@pytest.mark.asyncio
async def test_catalog(monkeypatch):
    async def catalog(host, token):
        assert host == "grafana"
        return {"query_prometheus", "unavailable"}
    monkeypatch.setattr(mcp_status, "catalog", catalog)
    assert (await mcp_status.inspect("github", ""))["status"] == "Sign in"
    row = await mcp_status.inspect("grafana", "")
    assert row["advertised"] == 2 and row["tools"] == ["query_prometheus"]
    assert "public_activity" in mcp_status.enabled("library","")
    assert "public_activity" not in mcp_status.enabled("library","token")


def test_history(monkeypatch):
    logger = Mock()
    monkeypatch.setattr(obs, "logger", logger, raising=False)
    monkeypatch.setattr(obs, "counters", {"requests": Mock()})
    monkeypatch.setattr(obs, "mcp_calls", Mock(), raising=False)
    async def resolve(body, request, route, stats):
        if route == "/agent":
            sources.record_call("library", "passages", "library", 4, True)
            sources.record_call("grafana", "query_prometheus", "traffic", 7, False)
        return "private answer", []
    monkeypatch.setattr(live, "resolve", resolve)
    client = TestClient(live.app)
    for route in ("/agent", "/ask"):
        response = client.post(route, json={"question":"private question"},
                               headers={"x-ops":"1","x-openai-api-key":"test"})
        assert response.status_code == 200
        raw = logger.emit.call_args.kwargs["body"]
        assert "private" not in raw
        event = json.loads(raw)
        assert event["trace_id"] == response.json()["trace_id"]
        if route == "/agent":
            assert event["tool_path"] == "library.passages (4 ms, ok) → grafana.query_prometheus (7 ms, failed)"
            assert [s["status"] for s in response.json()["tool_path"]] == ["ok","failed"]
        else:
            assert event["tool_path"] == "No tools"
    sources.record_call("github","list_commits","commits",1,True)
    assert obs.mcp_calls.add.call_count == 2
