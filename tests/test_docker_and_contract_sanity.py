"""Static infrastructure & API contract sanity checks (no Docker required)."""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

CONTRACT_ENDPOINTS = {
    "/api/v1/auth/demo-login",
    "/api/v1/auth/me",
    "/api/v1/chat/stream",
    "/api/v1/chat/resume",
    "/api/v1/chat/sessions",
    "/api/v1/chat/sessions/{session_id}/history",
    "/api/v1/dashboard/overview",
    "/api/v1/alerts/loss",
    "/api/v1/replenishment/requests",
    "/api/v1/replenishment/requests/{request_id}/decision",
    "/api/v1/c-client/menu",
    "/api/v1/c-client/member/{member_code}",
    "/api/v1/c-client/orders",
    "/api/v1/integrations/status",
    "/api/v1/integrations/dingtalk/webhook",
    "/api/v1/integrations/feishu/events",
    "/api/v1/integrations/mock-im/send",
    "/health",
}


def test_openapi_covers_all_18_contract_endpoints():
    from backend.app.main import app

    schema = app.openapi()
    paths = set(schema["paths"].keys())

    assert len(CONTRACT_ENDPOINTS) == 18
    missing = CONTRACT_ENDPOINTS - paths
    assert not missing, f"missing contract endpoints: {sorted(missing)}"
    assert CONTRACT_ENDPOINTS <= paths

    # Spot-check HTTP methods from the frozen contract.
    assert "post" in schema["paths"]["/api/v1/chat/stream"]
    assert "post" in schema["paths"]["/api/v1/chat/resume"]
    assert "post" in schema["paths"]["/api/v1/replenishment/requests/{request_id}/decision"]
    assert "post" in schema["paths"]["/api/v1/c-client/orders"]
    assert "post" in schema["paths"]["/api/v1/integrations/dingtalk/webhook"]


def test_mysql_users_script_is_pure_lf():
    script = ROOT / "infra" / "mysql" / "02-users.sh"
    assert script.exists()
    raw = script.read_bytes()
    assert b"\r\n" not in raw, "02-users.sh must use pure LF line endings for the MySQL container"
    assert b"\n" in raw


def test_nginx_disables_buffering_for_chat_sse():
    conf_path = ROOT / "infra" / "nginx" / "nginx.conf"
    assert conf_path.exists()
    conf = conf_path.read_text(encoding="utf-8")

    assert "proxy_buffering off;" in conf
    assert "proxy_read_timeout 300s;" in conf

    match = re.search(r"location\s+/api/v1/chat/\s*\{(.*?)\}", conf, re.DOTALL)
    assert match, "missing /api/v1/chat/ location block"
    chat_block = match.group(1)
    assert "proxy_buffering off;" in chat_block
    assert "proxy_http_version 1.1;" in chat_block


def test_env_example_and_compose_have_no_real_secrets():
    env_example = ROOT / ".env.example"
    compose = ROOT / "docker-compose.yml"
    assert env_example.exists()
    assert compose.exists()

    env_text = env_example.read_text(encoding="utf-8")
    compose_text = compose.read_text(encoding="utf-8")

    # Placeholders only, never a real key pattern.
    key_pattern = re.compile(r"sk-[A-Za-z0-9_\-]{16,}")
    assert not key_pattern.search(env_text)
    assert not key_pattern.search(compose_text)
    assert "your_openai_compatible_api_key" in env_text
    assert "change_me" in env_text

    # Compose must resolve runtime secrets from environment, never hard-coded.
    assert "${MYSQL_ROOT_PASSWORD" in compose_text
    assert "image: mysql:8" in compose_text
    assert "redis" in compose_text
    assert "nginx" in compose_text

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert "apikey" in gitignore.lower()
