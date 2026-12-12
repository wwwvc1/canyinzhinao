from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from backend.app.agent.mcp_bridge import fetch_mcp_capabilities
from backend.app.api.deps import get_current_user
from backend.app.core.security import DEMO_ACCOUNTS, RoleType, UserContext, create_access_token

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class DemoLoginRequest(BaseModel):
    role: RoleType


@router.post("/demo-login")
async def demo_login(req: DemoLoginRequest):
    """One-click login for the 3 zero-trust demo roles."""
    user_ctx = DEMO_ACCOUNTS.get(req.role)
    if user_ctx is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported demo role")
    token = create_access_token(user_ctx)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_ctx.model_dump(),
    }


@router.get("/me")
async def get_me(user_ctx: UserContext = Depends(get_current_user)):
    """Return authenticated user context and live MCP Server dynamic capabilities."""
    try:
        capabilities = await fetch_mcp_capabilities(user_ctx)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "MCP_UNAVAILABLE", "message": f"无法连接独立 MCP Server 获取权限能力：{exc}"},
        ) from exc
    return {
        "user": user_ctx.model_dump(),
        "mcp_capabilities": capabilities,
    }
