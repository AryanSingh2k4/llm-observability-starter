"""Read-only MCP service. Its whole filesystem view of the project is four mounted guides."""
from pathlib import Path
import re
import os
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

server = FastMCP("Project library", host="0.0.0.0", port=8100,
    stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=["library:8100","localhost:8100","127.0.0.1:8100"]))


@server.tool()
def passages() -> list[dict[str, str]]:
    """Return bounded, identified sections of the local project documentation."""
    result = []
    for path in sorted(Path("/library").glob("*.md")):
        text = path.read_text(encoding="utf-8")[:20000]
        for i, section in enumerate(re.split(r"(?m)(?=^#{1,3} )", text)):
            if not section.strip():
                continue
            for j in range(0, len(section), 1200):
                result.append({"source": f"{path.name} §{i+1}.{j//1200+1}",
                               "text": section[j:j+1200].strip()})
    return result


@server.tool()
async def public_activity(feed: str) -> list[dict]:
    """Read only public commit or issue summaries for this deployment's repository."""
    if feed not in ("commits", "issues"):
        raise ValueError("Unsupported feed")
    repo = os.getenv("GITHUB_REPO", "grafanamumbai/llm-observability-starter")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo):
        raise ValueError("Invalid repository")
    async with httpx.AsyncClient(timeout=12) as http:
        reply = await http.get(f"https://api.github.com/repos/{repo}/{feed}", params={"per_page":15})
        reply.raise_for_status()
        return [{"title":(row.get("title") or row.get("commit",{}).get("message",""))[:180],
                 "url":row["html_url"], "sha":row.get("sha"), "number":row.get("number")}
                for row in reply.json() if "pull_request" not in row][:5]


if __name__ == "__main__":
    server.run(transport="streamable-http")
