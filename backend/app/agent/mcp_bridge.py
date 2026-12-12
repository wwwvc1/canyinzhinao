from contextlib import asynccontextmanager
import json
from typing import Any

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
import httpx

from backend.app.core.config import get_settings
from backend.app.core.security import UserContext, sign_mcp_context


def build_mcp_client(user_ctx: UserContext) -> MultiServerMCPClient:
    """Create an official MultiServerMCPClient bound to the user's zero-trust HMAC headers."""
    settings = get_settings()
    headers = sign_mcp_context(user_ctx)
    return MultiServerMCPClient(
        {
            "catering": {
                "transport": "streamable_http",
                "url": settings.MCP_SERVER_URL,
                "headers": headers,
            }
        }
    )


@asynccontextmanager
async def open_mcp_tools_session(user_ctx: UserContext):
    """Open an authenticated MCP session and load role-filtered LangChain tools."""
    client = build_mcp_client(user_ctx)
    async with client.session("catering") as session:
        tools: list[BaseTool] = await load_mcp_tools(session)
        yield session, tools


async def fetch_mcp_capabilities(user_ctx: UserContext) -> dict[str, Any]:
    """Query the isolated MCP Server for dynamic tools and auth://current/capabilities resource."""
    settings = get_settings()
    headers = sign_mcp_context(user_ctx)
    async with httpx.AsyncClient(headers=headers, timeout=10.0) as http_client:
        async with streamable_http_client(settings.MCP_SERVER_URL, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.read_resource("auth://current/capabilities")
                raw = res.contents[0].text
                return json.loads(raw)
