"""GitHub device authorization for a single-user, single-worker Relay instance."""
import asyncio
import json
import os
import re
import secrets
import time

import httpx
from fastapi import APIRouter, HTTPException, Request

from .keystore import stored_key
from .sources import REPO, fetch

router = APIRouter(prefix="/github")
pending = {}
guard = asyncio.Lock()


def account():
    data = stored_key(slot="github")
    if data:
        return json.loads(data)
    return {"token": os.getenv("GITHUB_TOKEN", ""), "repo": REPO, "mode": "environment"}


def status():
    item = account()
    return dict(connected=bool(item["token"]), repo=item["repo"], login=item.get("login"),
                mode=item["mode"] if item["token"] else "public",
                client_id=os.getenv("GITHUB_CLIENT_ID") or stored_key(slot="github-client"),
                managed=bool(os.getenv("GITHUB_TOKEN")) and item["mode"]=="environment")


@router.get("/status")
def connection_status():
    return status()


def repository(request):
    repo = request.headers.get("x-relay-repo", REPO).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}",repo) or repo.split("/")[1] in (".",".."):
        raise HTTPException(400,"Enter the repository as owner/name.")
    return repo


async def github_login(path, **data):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post("https://github.com/login/"+path, data=data,
                                         headers={"Accept":"application/json"})
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502,"Could not contact GitHub sign-in. Check your connection and try again.") from None


async def verify(token, repo):
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.get("https://api.github.com/user",headers={"Authorization":"Bearer "+token})
            if response.status_code == 401:
                raise HTTPException(401,"GitHub rejected this credential. Connect again.")
            response.raise_for_status()
            login = response.json()["login"]
    except (httpx.HTTPError, KeyError, ValueError):
        raise HTTPException(502,"GitHub could not verify your account. Check token permissions or rate limits.") from None
    try:
        await asyncio.gather(fetch("commits",token,repo),fetch("issues",token,repo))
    except HTTPException:
        raise HTTPException(502,"GitHub identity verified, but MCP could not read commits and issues. Check the repository, Contents and Issues read permissions, and organization policy.") from None
    return login


async def connect(token, repo, mode):
    login = await verify(token,repo)
    stored_key(json.dumps(dict(token=token,repo=repo,mode=mode,login=login)),slot="github")
    pending.clear()
    return status()


@router.post("/token")
async def save_token(request:Request):
    token = request.headers.get("x-github-token","").strip()
    if not re.fullmatch(r"github_pat_[a-zA-Z0-9_]{20,255}",token):
        raise HTTPException(400,"Use a fine-grained GitHub token starting with github_pat_.")
    async with guard:
        return await connect(token,repository(request),"token")


@router.post("/start")
async def start(request:Request):
    repo = repository(request)
    client_id = os.getenv("GITHUB_CLIENT_ID") or request.headers.get("x-github-client","").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{16,32}",client_id):
        raise HTTPException(400,"Enter the public client ID from your GitHub OAuth app.")
    async with guard:
        result = await github_login("device/code",client_id=client_id,scope="read:user")
        if not all(result.get(k) for k in ("device_code","user_code","expires_in")):
            raise HTTPException(400,"Check the client ID and enable Device Flow in your GitHub OAuth app.")
        stored_key(client_id,slot="github-client")
        interval = max(5,int(result.get("interval",5)))
        pending.clear()
        pending.update(id=secrets.token_urlsafe(24),client=client_id,code=result["device_code"],
                       repo=repo,interval=interval,next=time.monotonic()+interval,
                       expires=time.monotonic()+result["expires_in"])
        return dict(id=pending["id"],user_code=result["user_code"],interval=interval,expires_in=result["expires_in"])


@router.post("/poll")
async def poll(request:Request):
    async with guard:
        if not pending or pending["id"] != request.headers.get("x-relay-flow"):
            raise HTTPException(410,"This sign-in is no longer active. Start again.")
        now = time.monotonic()
        if now >= pending["expires"]:
            pending.clear()
            raise HTTPException(410,"The sign-in code expired. Start again.")
        if now < pending["next"]:
            return {"interval":pending["interval"]}
        result = await github_login("oauth/access_token",client_id=pending["client"],device_code=pending["code"],
                                    grant_type="urn:ietf:params:oauth:grant-type:device_code")
        error = result.get("error")
        if error in ("authorization_pending","slow_down"):
            if error=="slow_down":
                pending["interval"] += 5
            pending["next"] = time.monotonic()+pending["interval"]
            return {"interval":pending["interval"]}
        repo = pending["repo"]
        pending.clear()
        if not result.get("access_token"):
            raise HTTPException(403,"GitHub authorization declined or expired. Start again.")
        return await connect(result["access_token"],repo,"oauth")


@router.post("/cancel")
async def cancel(request:Request):
    async with guard:
        if pending.get("id")==request.headers.get("x-relay-flow"):
            pending.clear()
    return {"cancelled":True}


@router.post("/test")
async def test_connection():
    item = account()
    if not item["token"]:
        raise HTTPException(409,"Connect GitHub first.")
    return {"login":await verify(item["token"],item["repo"])}


@router.post("/disconnect")
async def disconnect():
    async with guard:
        pending.clear()
        stored_key("",slot="github")
        return status()
