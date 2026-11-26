"""Test stdio or Streamable HTTP against a running local backend.
Creates one pending proposal; does not approve or apply it.
"""

import asyncio
from contextlib import asynccontextmanager
import sys
import subprocess
import time
import httpx
from pathlib import Path
from uuid import uuid4
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client



@asynccontextmanager
async def connect():
    backend = Path(__file__).resolve().parents[1] / "backend"
    if "--http" in sys.argv:
        from app.mcp.http import HttpSettings
        url = "http://127.0.0.1:8765/mcp"
        config = HttpSettings(_env_file=backend / ".env")
        if config.auth_mode != "tunnel" or not config.tunnel_token:
            raise RuntimeError("Configure MCP_TUNNEL_TOKEN and run the loopback MCP listener first")
        async with httpx.AsyncClient(trust_env=False) as client:
            unauthorized = await client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/list",
            })
            assert unauthorized.status_code == 401, unauthorized.status_code
            client.headers["Authorization"] = f"Bearer {config.tunnel_token.get_secret_value()}"
            async with streamable_http_client(url, http_client=client) as (read, write, _):
                yield read, write
        return

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "app.mcp.server"], cwd=str(backend)
    )
    async with stdio_client(params) as (read, write):
        yield read, write


async def main():
    async with connect() as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert {
                "get_record_schemas",
                "list_records",
                "get_record",
                "get_team_workload",
                "propose_changes",
                "list_proposals",
                "get_activity",
                "list_comments",
                "list_comment_replies",
                "get_comment",
            } <= names
            schemas = await session.call_tool("get_record_schemas", {})
            assert not schemas.isError, schemas.content
            assert "technical" in str(schemas.content)
            rows = await session.call_tool("list_records", {"kind": "projects"})
            assert not rows.isError
            proposal = await session.call_tool(
                "propose_changes",
                {
                    "proposal": {
                        "request_key": "smoke-" + str(uuid4()),
                        "explanation": "MCP smoke test: create a disposable sample project",
                        "operations": [
                            {
                                "kind": "projects",
                                "action": "create",
                                "data": {
                                    "name": "MCP smoke test — pending only",
                                    "description": "Disposable test proposal. Reject after verifying the integration.",
                                },
                            }
                        ],
                    }
                },
            )
            assert not proposal.isError, proposal.content
            assert "pending" in str(proposal.content)
            print(
                f"MCP protocol passed: {len(names)} tools discovered; live reads and pending proposal verified."
            )


if __name__ == "__main__":
    process = None
    try:
        if "--start-backend" in sys.argv:
            backend = Path(__file__).resolve().parents[1] / "backend"
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=backend,
            )
            for attempt in range(50):
                try:
                    if (
                        httpx.get(
                            "http://127.0.0.1:8000/api/health", trust_env=False
                        ).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Backend failed to start")
        asyncio.run(main())
    finally:
        if process:
            process.terminate()
            process.wait(timeout=10)
