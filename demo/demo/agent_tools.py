"""Agent policy and verified automatic GitHub writes for the local Relay instance."""
import asyncio
import json
import re
import base64
from urllib.parse import quote
from time import perf_counter

import httpx
from fastapi import APIRouter, HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel

from . import github_auth, keystore, observe as obs, sources

router = APIRouter()
CHANGES = {
    "create_or_update_file": "Save a file",
    "create_branch": "Create a branch",
    "create_pull_request": "Open a pull request",
}
READS = {
    "github": set("""search_repositories get_file_contents list_branches list_commits
        list_issues list_pull_requests list_releases list_tags get_latest_release get_me
        get_release_by_tag get_tag""".split()),
    "grafana": set("""alerting_rules_read alerting_silences_read analyze_loki_labels
        diff_tempo_traces get_dashboard_by_uid get_dashboard_panel_queries get_dashboard_property
        get_dashboard_summary get_tempo_trace get_tempo_traceql_docs list_dashboard_versions
        list_datasources list_loki_label_names list_loki_label_values list_prometheus_label_names
        list_prometheus_label_values list_prometheus_metric_metadata list_prometheus_metric_names
        list_tempo_attribute_names list_tempo_attribute_values query_loki_logs query_loki_patterns
        query_loki_stats query_prometheus query_prometheus_histogram query_tempo_exceptions
        query_tempo_metrics search_tempo_traces""".split()),
    "library": {"passages", "public_activity"},
}
LABELS = {
    "passages":"Read project guides", "public_activity":"Checked public activity",
    "get_file_contents":"Read files or folders", "search_repositories":"Searched for a repository",
    "get_me":"Checked GitHub account", "query_loki_logs":"Checked logs",
    "query_prometheus":"Checked metrics", "search_tempo_traces":"Checked traces",
    "alerting_rules_read":"Checked alert rules", "get_dashboard_summary":"Read dashboard summary",
    **CHANGES,
}
schemas = {}



def label(tool):
    return LABELS.get(tool,tool.replace("_"," ").capitalize())


def supported(host, token):
    names = READS[host].copy()
    if host == "github":
        return names | CHANGES.keys() if token else set()
    if host == "library" and token:
        names.discard("public_activity")
    return names


def disabled():
    path = keystore.ROOT / "data" / "disabled-tools.json"
    return set(json.loads(path.read_text())) if path.exists() else set()


def available(host, tool, token):
    return (tool in supported(host, token) and tool in schemas.get(host,{})
            and host+"."+tool not in disabled())


class Setting(BaseModel):
    server: str
    tool: str
    enabled: bool


@router.post("/mcp/setting")
async def setting(body: Setting):
    host, name = body.server, body.tool
    if name not in schemas.get(host,{}) or name not in supported(host,github_auth.account()["token"]):
        raise HTTPException(400,"Tool unavailable.")
    names = disabled()
    key = host+"."+name
    (names.discard if body.enabled else names.add)(key)
    keystore.write_private(keystore.ROOT/"data"/"disabled-tools.json",json.dumps(sorted(names)).encode())
    from . import mcp_status
    return mcp_status.publish()


def functions(token):
    blocked = disabled()
    result = {}
    for host, catalog in schemas.items():
        for name, spec in catalog.items():
            if name not in supported(host,token) or host+"."+name in blocked:
                continue
            schema = spec.inputSchema
            if name=="create_or_update_file":
                schema = dict(schema,properties={k:v for k,v in schema["properties"].items()
                                                 if k!="allow_symlink_write"})
            result[host+"__"+name] = dict(type="function",name=host+"__"+name,
                strict=False,description=("Runs immediately. Only for explicit user requests. " if name in CHANGES else "")+
                ("Search the local starter guides for the current question. No live data." if name=="passages" else (spec.description or label(name))[:240]),parameters=schema)
    return result


def check_repo(host,name,args,account,question):
    if host!="github" or name in ("get_me","search_repositories"):
        return
    owner, repo = args.get("owner",""),args.get("repo","")
    if not (isinstance(owner,str) and isinstance(repo,str) and re.fullmatch(r"[a-zA-Z0-9-]{1,39}",owner) and re.fullmatch(r"[\w.-]+",repo,re.ASCII)
            and repo not in (".","..")):
        raise ValueError()
    target = owner+"/"+repo
    mentions = re.findall(r"(?<![\w.-])(?:[\w-]+/)?[\w.-]+",question.lower())
    mentions=[m.rstrip(".") for m in mentions]
    if name in CHANGES and target.lower()==account["repo"].lower():
        other_repo=any(m.endswith("/"+repo.lower()) and m!=target.lower() for m in mentions)
        named=re.findall(r"(?i)\b([\w.-]+)\s+repo(?:sitory)?\b",question)
        if other_repo or any("-" in word and word.lower()!=repo.lower() for word in named):
            raise HTTPException(400,"Wrong repository selected. Include the full owner/repository in your request.")
    if target.lower()!=account["repo"].lower() and not (
        target.lower() in mentions or (repo.lower() in mentions and owner.lower()==(account.get("login") or "").lower())):
        raise HTTPException(400,"Specify the target as owner/repository in your question.")
    if not isinstance(args.get("path",""),str):
        raise ValueError()
    path = args.get("path","").lower()
    if ".." in path.split("/") or re.search(r"(^|/)(\.env|\.ssh|\.git/|credentials|id_rsa)|\.(pem|key|p12)$",path):
        raise HTTPException(400,"This path is restricted.")


async def _invoke(host,name,args,token):
    headers = {}
    if host=="github":
        headers["Authorization"]="Bearer "+token
        if name not in CHANGES:
            headers["X-MCP-Readonly"]="true"
    else:
        obs.propagation.inject(headers)
    async with httpx.AsyncClient(headers=headers,timeout=24) as client:
        async with streamable_http_client(sources.SERVERS[host],http_client=client) as (r,w,_):
            async with ClientSession(r,w) as session:
                await session.initialize()
                result=await session.call_tool(name,args)
    if result.isError:
        detail=" ".join(getattr(c,"text","") for c in result.content).lower()
        hint="Check the repository, branch and token permissions."
        if any(k in detail for k in ("403","permission","forbidden","401")):
            hint="Check token write access and branch protection."
        elif any(k in detail for k in ("409","422","already exists","sha")):
            hint="Check for an existing branch or pull request, or refresh the file version."
        elif "404" in detail:
            hint="Check the repository name and token access."
        raise Rejected(hint)
    data=result.structuredContent
    if data is None:
        data="\n".join(getattr(c,"text","") or getattr(getattr(c,"resource",None),"text","")
                       for c in result.content)
    text=data if isinstance(data,str) else json.dumps(data,ensure_ascii=False)
    return text[:6500]


async def read(host,name,args,token):
    if name not in READS[host] or not available(host,name,token):
        raise HTTPException(403,"This read tool is disabled.")
    start=perf_counter()
    ok=False
    with obs.stage("execute_tool "+name) as span:
        span.set_attribute("gen_ai.tool.name",name)
        try:
            text=await asyncio.wait_for(_invoke(host,name,args,token),28)
            ok=True
            return text
        except Exception:
            span.set_status(obs.trace.StatusCode.ERROR)
            return "Read failed. Check access and parameters. Do not guess results."
        finally:
            sources.record_call(host,name,label(name),(perf_counter()-start)*1000,ok)


def audit(trace_id, tool, state, ms=0):
    event=dict(trace_id=trace_id,change=label(tool),decision=state,ms=round(ms),tool=tool)
    if obs.counters:
        obs.logger.emit(body=json.dumps(event),attributes={"event.name":"relay.change"})


class Rejected(Exception):
    pass


def validate(name,args,account):
    if name not in CHANGES or not available("github",name,account["token"]):
        raise HTTPException(403,"This change is unavailable.")
    schema=schemas["github"][name].inputSchema
    if (set(args)-set(schema["properties"]) or set(schema.get("required",[]))-set(args)
        or "allow_symlink_write" in args or len(json.dumps(args))>60000
        or any(not isinstance(v,bool if k in ("draft","maintainer_can_modify") else str) for k,v in args.items())
        or any(isinstance(v,str) and k not in ("body","content","message") and
               (v.strip()!=v or not v or not v.isprintable()) for k,v in args.items())
        or re.search(r"[\u202a-\u202e\u2066-\u2069]",json.dumps(args,ensure_ascii=False))):
        raise HTTPException(400,"Invalid change. Ask for a simpler change.")
    if name=="create_or_update_file" and not args.get("branch"):
        raise HTTPException(400,"Specify a target branch.")
    if account.get("mode")!="token" or account!=github_auth.account():
        raise HTTPException(403,"Connect your repository token before making automatic changes.")


async def github_get(account,args,endpoint,params=None):
    url=f"https://api.github.com/repos/{args['owner']}/{args['repo']}/{endpoint}"
    async with httpx.AsyncClient(timeout=6,headers={"Authorization":"Bearer "+account["token"]}) as client:
        response=await client.get(url,params=params)
        response.raise_for_status()
        return response.json()


async def verify(name,args,account,reply):
    if name=="create_or_update_file":
        path=quote(args["path"].lstrip("/"),safe="/")
        data=await github_get(account,args,"contents/"+path,{"ref":args["branch"]})
        return (data["type"]=="file" and data["encoding"]=="base64"
                and base64.b64decode(data["content"])==args["content"].encode())
    if name=="create_branch":
        branch=await github_get(account,args,"branches/"+quote(args["branch"],safe=""))
        return branch["name"]==args["branch"] and branch["commit"]["sha"]==reply["object"]["sha"]
    number=reply.get("number")
    if not number:
        match=re.search(r"/pulls?/(\d+)",reply.get("url",""))
        number=match.group(1) if match else None
    if not str(number).isdigit():
        return False
    pr=await github_get(account,args,"pulls/"+str(number))
    return (pr["head"]["ref"]==args["head"].split(":")[-1] and pr["base"]["ref"]==args["base"]
            and pr["title"]==args["title"] and (pr.get("body") or "")==args.get("body","")
            and pr["state"]=="open" and pr["draft"]==args.get("draft",False))


async def execute(name,args,account,stats):
    tid=format(obs.trace.get_current_span().get_span_context().trace_id,"032x")
    start=perf_counter()
    state="Could not verify"
    hint="Check GitHub before trying again. The change may already be there."
    target=f"{args.get('owner')}/{args.get('repo')}"
    if name=="create_or_update_file":
        target+=f" · {args.get('branch')} · {args.get('path')}"
    elif name=="create_branch":
        target+=" · "+str(args.get("branch"))
    else:
        target+=f" · {args.get('head')} → {args.get('base')}"
    sent=False
    with obs.stage("GitHub "+name) as span:
        span.set_attribute("gen_ai.tool.name",name)
        try:
            validate(name,args,account)
            if perf_counter()-stats.get("started",start)>95:
                raise HTTPException(408,"Too little time left to verify. No write sent. Try a shorter request.")
            audit(tid,name,"Started")
            sent=True
            raw=await asyncio.wait_for(_invoke("github",name,args,account["token"]),32)
            reply={} if name=="create_or_update_file" else json.loads(raw)
            with obs.stage("Check saved change"):
                if await asyncio.wait_for(verify(name,args,account,reply),10):
                    state="Verified"
                    hint="GitHub returned the expected result."
                else:
                    hint="GitHub returned a different result. Check it before retrying."
        except HTTPException as exc:
            state,hint="Blocked",exc.detail
        except Rejected as exc:
            state,hint="Failed",str(exc)
        except httpx.HTTPStatusError as exc:
            hint=f"GitHub returned HTTP {exc.response.status_code} during verification. Check repository access before retrying."
        except Exception:
            # Transport errors can occur after GitHub accepted a write. Never replay.
            pass
        finally:
            ms=(perf_counter()-start)*1000
            if state!="Verified":
                span.set_status(obs.trace.StatusCode.ERROR)
            if sent:
                sources.record_call("github",name,label(name),ms,state=="Verified")
            stats["change_status"]=state
            audit(tid,name,state,ms)
    return f"{state} · {label(name)}\n{target}\n{hint}"
