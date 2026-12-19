"""Provider and MCP contract checks without credentials or network exports."""
import json

import httpx
import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from demo import live, sources


def test_read_scopes():
    assert sources.operation("issues","")[0]=="library"
    assert sources.operation("issues","token")[0:2]==("github","list_issues")
    assert sources.operation("commits","token")[1]=="list_commits"
    assert sources.operation("logs","token")[0]=="grafana"
    assert "ops-assistant" in sources.OPERATIONS["traffic"][2]["expr"]


@pytest.fixture(autouse=True)
def isolate_credentials(monkeypatch, tmp_path):
    from demo import keystore
    monkeypatch.setattr(keystore, "ROOT", tmp_path)
    monkeypatch.setattr(live.mcp_status,"snapshot",{"checked":1})
    monkeypatch.setattr(live.agent,"available",lambda *a: True)
    monkeypatch.setattr(live.agent,"functions",lambda token: {key:dict(type="function",name=key) for key in ("library__public_activity","library__passages")})


def test_saved_credential(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    key = "sk-test-" + "a"*28
    client = TestClient(live.app)
    assert client.post("/settings/save",headers={"x-openai-api-key":key}).status_code == 403
    for value in (key, key+"b"):
        reply = client.post("/settings/save",headers={"x-ops":"1","x-openai-api-key":value})
        assert reply.json()["saved"] and value not in reply.text
        assert value.encode() not in (tmp_path / "data" / "openai").read_bytes()
        assert live.credential(Request({"type":"http","headers":[]}),"OPENAI_API_KEY")==value
    other = TestClient(live.app)
    assert other.get("/health").json()["openai"]
    assert other.post("/settings/save",headers={"x-ops":"1","x-openai-api-key":"invalid"}).status_code==400
    assert live.stored_key()==key+"b"
    assert not other.post("/settings/forget",headers={"x-ops":"1"}).json()["openai"]
    assert not live.stored_key()


def test_local_only(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY",raising=False)
    client=TestClient(live.app)
    assert client.post("/agent",json={"question":"help"},headers={"x-ops":"1"}).status_code==401
    assert client.post("/models",headers={"x-ops":"1","Origin":"https://example.com"}).status_code==403
    assert client.post("/models",headers={"Host":"example.com"}).status_code==400
    assert client.get("/assets/app.js").text.startswith("const $")
    assert client.get("/health").json()["openai"] is False


@pytest.mark.asyncio
async def test_retrieval_tool_and_stream(monkeypatch):
    seen=[]
    async def read(action,token=""):
        seen.append(action)
        if action=="library":
            return [{"source":"a","text":"latency"},{"source":"b","text":"billing"}]
        return [{"title":"Latest change"}]

    def provider(request):
        payload=json.loads(request.content)
        if request.url.path.endswith("embeddings"):
            return httpx.Response(200,json={"data":[{"index":i,"embedding":v} for i,v in
                enumerate([[1,0],[1,0],[0,1]][:len(payload["input"])])],"usage":{"total_tokens":5}})
        if payload["input"][-1].get("role")=="user":
            output=[dict(type="function_call",name="library__passages",call_id="guide",arguments="{}")]
        elif payload["input"][-1].get("call_id")=="guide":
            output=[dict(type="function_call",name="library__public_activity",call_id="a",arguments='{"feed":"commits"}')]
        else:
            assert "Latest change" in payload["input"][-1]["output"]
            output=[dict(type="message",content=[dict(type="output_text",text="Found commits [1]")])]
        event=dict(type="response.completed",response=dict(output=output,usage=dict(input_tokens=10,output_tokens=8)))
        return httpx.Response(200,text='data: {"type":"response.output_text.delta"}\n\ndata: '+json.dumps(event)+'\n\n')

    monkeypatch.setattr(sources,"_cache",{})
    monkeypatch.setattr(sources,"fetch",read)
    async def activity(host,name,args,token):
        return json.dumps(await read(args["feed"]))
    monkeypatch.setattr(live.agent,"read",activity)
    monkeypatch.setattr(live,"openai",lambda r:httpx.AsyncClient(base_url="https://example.org/",transport=httpx.MockTransport(provider)))
    stats={}
    text,docs=await live.resolve(live.Question(question="changes"),Request({"type":"http","headers":[]}),"/agent",stats)
    assert docs[0]["source"]=="a" and text=="Found commits [1]"
    assert seen==["library","commits"]
    assert stats["input_tokens"]==30 and stats["output_tokens"]==24
    assert stats["ttft"]>=0 and stats["embedding_tokens"]==5


@pytest.mark.asyncio
@pytest.mark.parametrize("action",["delete_repository","logs"])
async def test_reject_unavailable_or_repeated_tool(monkeypatch,action):
    async def generate(*args):
        return [dict(type="function_call",name="library__public_activity" if action=="logs" else action,call_id="abc",arguments='{"feed":"issues"}')]
    async def empty(*args):
        return []
    monkeypatch.setattr(live,"generate",generate)
    monkeypatch.setattr(live.agent,"read",empty)
    monkeypatch.setattr(live,"retrieve",empty)
    monkeypatch.setattr(live,"openai",lambda r:httpx.AsyncClient())
    with pytest.raises(HTTPException,match="Duplicate or unavailable"):
        await live.resolve(live.Question(question="test"),Request({"type":"http","headers":[]}),"/agent",{})
