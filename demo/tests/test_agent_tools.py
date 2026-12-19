"""No credentials, network or writes to GitHub."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from demo import live, agent_tools as agent

NAME="create_or_update_file"
ARGS=dict(owner="pat",repo="graphana-test",branch="main",message="Add README",
          path="README.md",content="private document")
HEADERS={"x-ops":"1","x-openai-api-key":"test"}


@pytest.fixture
def env(tmp_path,monkeypatch):
    account=dict(mode="token",login="pat",repo="pat/starter",token="private token")
    monkeypatch.setattr(agent.keystore,"ROOT",tmp_path)
    monkeypatch.setattr(agent.github_auth,"account",lambda:account.copy())
    monkeypatch.setattr(live.mcp_status,"snapshot",dict(checked=1,servers=[]))
    spec=SimpleNamespace(inputSchema={"type":"object","properties":{k:{"type":"string"} for k in ARGS},
                                      "required":list(ARGS)},description="Save file")
    monkeypatch.setattr(agent,"schemas",{"github":{NAME:spec,"delete_file":spec,"get_file_contents":spec}})
    monkeypatch.setattr(agent.obs,"counters",{"requests":Mock()})
    monkeypatch.setattr(agent.obs,"logger",Mock(),raising=False)
    monkeypatch.setattr(agent.obs,"mcp_calls",Mock(),raising=False)
    invoke=AsyncMock(return_value="OK")
    monkeypatch.setattr(agent,"_invoke",invoke)
    return TestClient(live.app),account,invoke


@pytest.mark.parametrize("case,expected",[
    ("success","Verified"),("mismatch","Could not verify"),("timeout","Could not verify"),
    ("rejected","Failed"),("read_timeout","Could not verify"),("oauth","Blocked")])
def test_auto(env,monkeypatch,case,expected):
    client,account,invoke=env
    async def generate(*args):
        return [dict(type="function_call",call_id="1",name="github__"+NAME,arguments=json.dumps(ARGS))]
    monkeypatch.setattr(live,"generate",generate)
    content=b"wrong" if case=="mismatch" else ARGS["content"].encode()
    get=AsyncMock(return_value=dict(type="file",encoding="base64",content=agent.base64.b64encode(content).decode()))
    monkeypatch.setattr(agent,"github_get",get)
    if case=="timeout":
        invoke.side_effect=TimeoutError()
    if case=="rejected":
        invoke.side_effect=agent.Rejected("Check token access")
    if case=="read_timeout":
        get.side_effect=TimeoutError()
    if case=="oauth":
        account["mode"]="oauth"
    resp=client.post("/agent",headers=HEADERS,json={"question":"Create a README in graphana-test"})
    assert resp.json()["change_status"]==expected
    assert invoke.await_count==int(case!="oauth")
    assert get.await_count==int(case in ("success","mismatch","read_timeout"))
    assert "private" not in str(agent.obs.logger.emit.call_args_list)
    assert expected in str(agent.obs.logger.emit.call_args_list)


@pytest.mark.asyncio
async def test_branch_and_pr(env,monkeypatch):
    _,account,_=env
    get=AsyncMock(return_value={"name":"docs","commit":{"sha":"abc"}})
    monkeypatch.setattr(agent,"github_get",get)
    for sha in ["abc","def"]:
        assert await agent.verify("create_branch",{"branch":"docs"},account,{"object":{"sha":sha}})==(sha=="abc")
    get.return_value=dict(head={"ref":"docs"},base={"ref":"main"},title="Docs",state="open",draft=False)
    for title in ["Docs","Other"]:
        assert await agent.verify("create_pull_request",dict(head="docs",base="main",title=title),account,{"number":1})==(title=="Docs")


@pytest.mark.asyncio
async def test_disabled_and_wrong_repo(env):
    client,account,invoke=env
    assert client.post("/mcp/setting",headers=HEADERS,json=dict(server="github",tool=NAME,enabled=False)).is_success
    assert "github__"+NAME not in agent.functions(account["token"])
    with pytest.raises(agent.HTTPException):
        agent.check_repo("github",NAME,ARGS,account,"some other repository")
    with pytest.raises(agent.HTTPException):
        await agent.read("github",NAME,ARGS,account["token"])
    invoke.assert_not_awaited()
