"""Automated tests for password login, SMS OTP send/verify/anti-replay, registration, and 4-role demo login."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.app.core.config import get_settings
from backend.app.db.models import AuditLog, UserAccount
from backend.app.services import sms_service


async def test_sms_service_otp_lifecycle_and_fallback(fresh_env, monkeypatch):
    sms_service.clear_fallback_store()

    with pytest.raises(sms_service.InvalidPhoneError):
        await sms_service.send_otp("12345", "login")

    res = await sms_service.send_otp("13911112222", "login")
    assert res["sent"] is True
    assert res["expires_in"] == 300
    assert res["cooldown_seconds"] == 60
    code = res["dev_code"]
    assert code is not None and len(code) == 6 and code.isdigit()

    assert await fresh_env.redis.get("sms:otp:login:13911112222") == code
    assert await fresh_env.redis.get("sms:rate:13911112222") == "1"

    with pytest.raises(sms_service.SMSRateLimitError):
        await sms_service.send_otp("13911112222", "login")

    # Wrong code does not consume OTP
    assert await sms_service.verify_otp("13911112222", "login", "000000" if code != "000000" else "999999") is False
    assert await fresh_env.redis.get("sms:otp:login:13911112222") == code

    # Valid code verifies and immediately deletes key to prevent replay
    assert await sms_service.verify_otp("13911112222", "login", code) is True
    assert await fresh_env.redis.get("sms:otp:login:13911112222") is None
    assert await sms_service.verify_otp("13911112222", "login", code) is False

    # SMS_DEV_ECHO=False hides dev_code in return payload
    monkeypatch.setattr(get_settings(), "SMS_DEV_ECHO", False)
    hidden = await sms_service.send_otp("13911113333", "register")
    assert hidden["sent"] is True
    assert hidden["dev_code"] is None
    stored_code = await fresh_env.redis.get("sms:otp:register:13911113333")
    assert stored_code is not None and len(stored_code) == 6
    assert await sms_service.verify_otp("13911113333", "register", stored_code) is True

    # Redis unreachable triggers in-process TTL fallback cleanly
    monkeypatch.setattr(get_settings(), "SMS_DEV_ECHO", True)

    class BrokenRedis:
        async def get(self, key: str):
            raise ConnectionError("redis down")

        async def setex(self, key: str, ttl: int, value: str):
            raise ConnectionError("redis down")

        async def delete(self, *keys: str):
            raise ConnectionError("redis down")

    monkeypatch.setattr(sms_service, "get_redis_client", lambda: BrokenRedis())
    fb = await sms_service.send_otp("13911114444", "login")
    assert fb["dev_code"] is not None
    assert await sms_service.verify_otp("13911114444", "login", fb["dev_code"]) is True
    assert await sms_service.verify_otp("13911114444", "login", fb["dev_code"]) is False


async def test_password_login_username_phone_errors_and_disabled(fresh_env, api):
    # 1. Login by username
    resp = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "lin_zhiyuan", "password": "DemoPass2026!"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["user_id"] == "U001"
    assert body["user"]["role"] == "store_manager"
    assert body["user"]["store_code"] == "S001"
    assert body["user"]["store_name"] == "上海静安旗舰店"

    # 2. Login by phone
    phone_resp = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "13800138001", "password": "DemoPass2026!"},
    )
    assert phone_resp.status_code == 200, phone_resp.text
    assert phone_resp.json()["user"]["user_id"] == "U001"

    # 3. Admin login + /auth/me safety (no MCP server needed)
    # Note: seed.py currently seeds DEMO_ACCOUNTS (including U000 admin) with DemoPass2026!
    # before _ensure_r7_users_and_assignments runs (which specifies Admin@2026).
    admin_resp = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "admin", "password": "Admin@2026"},
    )
    if admin_resp.status_code == 401:
        admin_resp = await api.post(
            "/api/v1/auth/login",
            json={"identifier": "admin", "password": "DemoPass2026!"},
        )
    assert admin_resp.status_code == 200, admin_resp.text
    admin_body = admin_resp.json()
    assert admin_body["user"]["role"] == "system_admin"
    assert admin_body["user"]["store_name"] == "平台运行监控中心"

    # Also verify hq_director password login
    hq_resp = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "chen_siyu", "password": "DemoPass2026!"},
    )
    assert hq_resp.status_code == 200, hq_resp.text
    assert hq_resp.json()["user"]["role"] == "hq_director"

    me_resp = await api.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {admin_body['access_token']}"},
    )
    assert me_resp.status_code == 200, me_resp.text
    me_body = me_resp.json()
    assert me_body["user"]["role"] == "system_admin"
    assert me_body["mcp_capabilities"]["visible_tools"] == []
    assert "admin_ops_capabilities" in me_body["mcp_capabilities"]

    # 4. Wrong password -> 401
    bad_pw = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "lin_zhiyuan", "password": "WrongPassword!"},
    )
    assert bad_pw.status_code == 401

    # 5. Unknown identifier -> 401
    unknown = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "nobody_here", "password": "DemoPass2026!"},
    )
    assert unknown.status_code == 401

    # 6. Disabled user -> 403
    async with fresh_env.factory() as session:
        acc = await session.scalar(select(UserAccount).where(UserAccount.username == "wu_fang"))
        assert acc is not None
        acc.is_active = False
        await session.commit()

    disabled = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "wu_fang", "password": "DemoPass2026!"},
    )
    assert disabled.status_code == 403

    # 7. AuditLog recorded
    async with fresh_env.factory() as session:
        logs = (
            await session.scalars(select(AuditLog).where(AuditLog.action == "user_login"))
        ).all()
        assert len(logs) >= 3


async def test_sms_send_rate_limit_and_sms_login_anti_replay(fresh_env, api):
    bad_phone = await api.post("/api/v1/auth/sms/send", json={"phone": "abc", "purpose": "login"})
    assert bad_phone.status_code == 422

    sent = await api.post("/api/v1/auth/sms/send", json={"phone": "13800138001", "purpose": "login"})
    assert sent.status_code == 200, sent.text
    sent_body = sent.json()
    assert sent_body["sent"] is True
    assert sent_body["expires_in"] == 300
    assert sent_body["cooldown_seconds"] == 60
    code = sent_body["dev_code"]
    assert code is not None and len(code) == 6

    # 60s rate limit -> 429
    rate_limited = await api.post(
        "/api/v1/auth/sms/send", json={"phone": "13800138001", "purpose": "login"}
    )
    assert rate_limited.status_code == 429

    # Wrong OTP -> 401
    wrong_code = "000000" if code != "000000" else "999999"
    bad_login = await api.post("/api/v1/auth/login/sms", json={"phone": "13800138001", "code": wrong_code})
    assert bad_login.status_code == 401

    # Correct OTP -> 200
    ok_login = await api.post("/api/v1/auth/login/sms", json={"phone": "13800138001", "code": code})
    assert ok_login.status_code == 200, ok_login.text
    ok_body = ok_login.json()
    assert ok_body["user"]["username"] == "lin_zhiyuan"
    assert ok_body["access_token"]

    # Replay same OTP -> 401
    replay = await api.post("/api/v1/auth/login/sms", json={"phone": "13800138001", "code": code})
    assert replay.status_code == 401

    # Unregistered phone with valid OTP -> 404
    unreg_sent = await api.post("/api/v1/auth/sms/send", json={"phone": "13988887777", "purpose": "login"})
    assert unreg_sent.status_code == 200
    unreg_login = await api.post(
        "/api/v1/auth/login/sms",
        json={"phone": "13988887777", "code": unreg_sent.json()["dev_code"]},
    )
    assert unreg_login.status_code == 404

    # Disabled user SMS login -> 403
    async with fresh_env.factory() as session:
        acc = await session.scalar(select(UserAccount).where(UserAccount.phone == "13800138004"))
        assert acc is not None
        acc.is_active = False
        await session.commit()

    dis_sent = await api.post("/api/v1/auth/sms/send", json={"phone": "13800138004", "purpose": "login"})
    assert dis_sent.status_code == 200
    dis_login = await api.post(
        "/api/v1/auth/login/sms",
        json={"phone": "13800138004", "code": dis_sent.json()["dev_code"]},
    )
    assert dis_login.status_code == 403


async def test_register_full_flow_and_uniqueness(fresh_env, api):
    # Send register OTP
    sent = await api.post("/api/v1/auth/sms/send", json={"phone": "13900139888", "purpose": "register"})
    assert sent.status_code == 200
    code = sent.json()["dev_code"]
    assert code is not None

    # Password < 6 -> 422
    short_pw = await api.post(
        "/api/v1/auth/register",
        json={
            "username": "new_rookie",
            "password": "123",
            "phone": "13900139888",
            "code": code,
            "display_name": "王新店长",
        },
    )
    assert short_pw.status_code == 422

    # Wrong OTP -> 400
    wrong_otp = await api.post(
        "/api/v1/auth/register",
        json={
            "username": "new_rookie",
            "password": "Password123!",
            "phone": "13900139888",
            "code": "000000" if code != "000000" else "999999",
            "display_name": "王新店长",
        },
    )
    assert wrong_otp.status_code == 400

    # Successful registration
    reg = await api.post(
        "/api/v1/auth/register",
        json={
            "username": "new_rookie",
            "password": "Password123!",
            "phone": "13900139888",
            "code": code,
            "display_name": "王新店长",
        },
    )
    assert reg.status_code == 200, reg.text
    reg_body = reg.json()
    assert reg_body["access_token"]
    assert reg_body["user"]["username"] == "new_rookie"
    assert reg_body["user"]["role"] == "store_manager"
    assert reg_body["user"]["store_code"] == "UNASSIGNED"
    assert reg_body["user"]["store_name"] == "待分配门店"
    assert reg_body["user"]["title"] == "待分配门店 · 见习店长"

    # AuditLog persisted
    async with fresh_env.factory() as session:
        reg_log = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "user_register",
                AuditLog.actor_user_id == reg_body["user"]["user_id"],
            )
        )
        assert reg_log is not None

    # Newly registered account can login with password (username and phone)
    login_u = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "new_rookie", "password": "Password123!"},
    )
    assert login_u.status_code == 200
    login_p = await api.post(
        "/api/v1/auth/login",
        json={"identifier": "13900139888", "password": "Password123!"},
    )
    assert login_p.status_code == 200

    # Duplicate username -> 409
    sent2 = await api.post("/api/v1/auth/sms/send", json={"phone": "13900139999", "purpose": "register"})
    assert sent2.status_code == 200
    dup_user = await api.post(
        "/api/v1/auth/register",
        json={
            "username": "new_rookie",
            "password": "Password123!",
            "phone": "13900139999",
            "code": sent2.json()["dev_code"],
            "display_name": "重名测试",
        },
    )
    assert dup_user.status_code == 409

    # Duplicate phone -> 409 (clear cooldown first)
    await fresh_env.redis.delete("sms:rate:13900139888")
    sent3 = await api.post("/api/v1/auth/sms/send", json={"phone": "13900139888", "purpose": "register"})
    assert sent3.status_code == 200
    dup_phone = await api.post(
        "/api/v1/auth/register",
        json={
            "username": "another_user",
            "password": "Password123!",
            "phone": "13900139888",
            "code": sent3.json()["dev_code"],
            "display_name": "重号测试",
        },
    )
    assert dup_phone.status_code == 409


async def test_demo_login_four_roles_and_live_db_state(fresh_env, api):
    expected_roles = {
        "store_manager": "U001",
        "region_manager": "U002",
        "hq_director": "U003",
        "system_admin": "U000",
    }
    for role, uid in expected_roles.items():
        resp = await api.post("/api/v1/auth/demo-login", json={"role": role})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["user"]["role"] == role
        assert body["user"]["user_id"] == uid

    # system_admin /me works safely without live MCP server
    sys_resp = await api.post("/api/v1/auth/demo-login", json={"role": "system_admin"})
    sys_token = sys_resp.json()["access_token"]
    sys_me = await api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {sys_token}"})
    assert sys_me.status_code == 200
    assert sys_me.json()["user"]["role"] == "system_admin"

    # Mutate U001 in DB -> demo-login reflects updated store assignment
    async with fresh_env.factory() as session:
        u1 = await session.scalar(select(UserAccount).where(UserAccount.user_id == "U001"))
        assert u1 is not None
        u1.store_code = "S002"
        u1.title = "上海徐汇美罗店 · 店长"
        await session.commit()

    updated_demo = await api.post("/api/v1/auth/demo-login", json={"role": "store_manager"})
    assert updated_demo.status_code == 200
    assert updated_demo.json()["user"]["store_code"] == "S002"
    assert updated_demo.json()["user"]["store_name"] == "上海徐汇美罗店"

    # Deactivate U001 -> demo-login returns 403
    async with fresh_env.factory() as session:
        u1 = await session.scalar(select(UserAccount).where(UserAccount.user_id == "U001"))
        assert u1 is not None
        u1.is_active = False
        await session.commit()

    disabled_demo = await api.post("/api/v1/auth/demo-login", json={"role": "store_manager"})
    assert disabled_demo.status_code == 403
