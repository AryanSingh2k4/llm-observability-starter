"""Read the actual MCP catalogs. Do not run tools during discovery."""
import asyncio
from time import time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from . import observe as obs
from . import github_auth, agent_tools as agent
from .sources import SERVERS

snapshot = {"servers": [], "checked": None}
states = {"Offline": 0, "Connected": 1, "Sign in": 2}
refresh_lock = asyncio.Lock()


def enabled(host, token):
    return agent.supported(host,token)


async def catalog(host, token):
    headers = {}
    if host == "github":
        headers = {"Authorization":"Bearer "+token}
    names = {}
    async with httpx.AsyncClient(headers=headers, timeout=10) as client:
        async with streamable_http_client(SERVERS[host], http_client=client) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize()
                cursor = None
                while True:
                    page = await session.list_tools(cursor=cursor)
                    names.update({tool.name:tool for tool in page.tools})
                    cursor = page.nextCursor
                    if not cursor:
                        break
    return names


async def inspect(host, token):
    row = dict(server=host, status="Offline", advertised=None, tools=[])
    if host == "github" and not token:
        agent.schemas[host]={}
        row["status"]="Sign in"
        return row
    try:
        names = await asyncio.wait_for(catalog(host, token), 15)
        agent.schemas[host]=names
        row.update(status="Connected",advertised=len(names),supported=sorted(set(names) & enabled(host,token)))
        row["tools"]=sorted(set(row["supported"])-{k.split(".",1)[1] for k in agent.disabled() if k.startswith(host+".")})
    except Exception:
        # Never export exception details, headers or remote tool descriptions.
        agent.schemas[host]={}
    return row


async def refresh():
    global snapshot
    async with refresh_lock:
        if snapshot["checked"] and time()-snapshot["checked"] < 3:
            return snapshot
        token = github_auth.account()["token"]
        rows = await asyncio.gather(*(inspect(host, token) for host in SERVERS))
        snapshot = dict(servers=rows, checked=int(time()))
        return publish()


def publish():
    blocked=agent.disabled()
    for row in snapshot["servers"]:
        row["tools"]=[n for n in row.get("supported",[]) if row["server"]+"."+n not in blocked]
        row["writes"]=[n for n in row.get("supported",[]) if n in agent.CHANGES]
        labels = {"server":row["server"]}
        obs.mcp_status.set(states[row["status"]], labels)
        obs.mcp_catalog.set(row["advertised"] if row["advertised"] is not None else -1, labels)
        obs.mcp_enabled.set(len(row["tools"]),labels)
    return snapshot


async def monitor():
    while True:
        try:
            await refresh()
        except Exception:
            snapshot["checked"] = None
        await asyncio.sleep(60)
