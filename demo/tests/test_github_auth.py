"""Test the local GitHub connection lifecycle without contacting a real account."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from demo import github_auth as auth, live, keystore

BASE={"x-ops":"1","x-relay-repo":"team/project"}
CLIENT={**BASE,"x-github-client":"A"*20}
TOKEN="github_pat_"+"t"*32


@pytest.fixture
def client(monkeypatch,tmp_path):
    monkeypatch.setattr(keystore,"ROOT",tmp_path)
    monkeypatch.delenv("GITHUB_TOKEN",raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_ID",raising=False)
    auth.pending.clear()
    async def verify(token,repo):
        assert token==TOKEN and repo=="team/project"
        return "developer"
    monkeypatch.setattr(auth,"verify",verify)
    return TestClient(live.app)


def device(monkeypatch,results):
    async def login(path,**data):
        if path=="device/code":
            assert data["scope"]=="read:user"
            return dict(user_code="ABCD-1234",device_code="device-private",expires_in=900,interval=5)
        assert data["device_code"]=="device-private"
        return results.pop(0)
    monkeypatch.setattr(auth,"github_login",login)


def test_device_flow(client,monkeypatch):
    device(monkeypatch,[{"error":"slow_down"},{"error":"authorization_pending"},{"access_token":TOKEN}])
    start=client.post("/github/start",headers=CLIENT)
    assert "device-private" not in start.text
    headers={**BASE,"x-relay-flow":start.json()["id"]}
    assert client.post("/github/poll",headers=BASE).status_code==410
    assert client.post("/github/poll",headers=headers).json()["interval"]==5
    for _ in range(2):
        auth.pending["next"]=0
        assert client.post("/github/poll",headers=headers).json()["interval"]==10
    auth.pending["next"]=0
    reply=client.post("/github/poll",headers=headers)
    assert reply.json()["login"]=="developer" and TOKEN not in reply.text
    assert not auth.pending
    assert client.post("/github/test",headers=BASE).json()["login"]=="developer"


@pytest.mark.parametrize("action",["cancel","expired","denied"])
def test_no_save_after_failure(client,monkeypatch,action):
    device(monkeypatch,[{"error":"access_denied"}])
    flow=client.post("/github/start",headers=CLIENT).json()["id"]
    headers={**BASE,"x-relay-flow":flow}
    auth.pending["next"]=0
    if action=="cancel":
        client.post("/github/cancel",headers=headers)
    if action=="expired":
        auth.pending["expires"]=0
    assert client.post("/github/poll",headers=headers).status_code in (403,410)
    assert not auth.pending and not auth.status()["connected"]


def test_encrypted_and_removable(client,monkeypatch,tmp_path):
    headers={**BASE,"x-github-token":TOKEN}
    keystore.stored_key("separate")
    assert client.post("/github/token",headers={**headers,"origin":"https://example.org"}).status_code==403
    assert client.post("/github/token",headers={**headers,"x-relay-repo":"../bad"}).status_code==400
    response=client.post("/github/token",headers=headers)
    assert response.json()["connected"] and TOKEN not in response.text
    assert TOKEN.encode() not in (tmp_path/"data"/"github").read_bytes()
    assert TOKEN not in client.get("/github/status").text
    async def denied(*args):
        raise HTTPException(403,"Denied")
    monkeypatch.setattr(auth,"verify",denied)
    assert client.post("/github/token",headers={**headers,"x-github-token":TOKEN+"x"}).status_code==403
    assert auth.account()["token"]==TOKEN
    assert not client.post("/github/disconnect",headers=BASE).json()["connected"]
    assert keystore.stored_key()=="separate"


@pytest.mark.asyncio
async def test_scoped_routing(monkeypatch):
    calls=[]
    async def read(*args):
        calls.append(args)
    monkeypatch.setattr(live,"fetch",read)
    account={"token":TOKEN,"repo":"team/project"}
    for action in ["commits","issues","logs","traffic"]:
        await live.lookup(action,account)
    assert calls==[("commits",TOKEN,"team/project"),("issues",TOKEN,"team/project"),("logs",),("traffic",)]
