"""SMS OTP service backed by Redis (with in-memory TTL fallback for local dev/offline tests)."""

from __future__ import annotations

import hmac
import logging
import re
import secrets
import time
from abc import ABC, abstractmethod
from typing import Any, Literal

import redis.asyncio as aioredis

from backend.app.core.config import get_settings
from backend.app.services import cache_service

logger = logging.getLogger("catering_ops.sms")

SMSPurpose = Literal["login", "register"]

PHONE_REGEX = re.compile(r"^1[3-9]\d{9}$")
OTP_REGEX = re.compile(r"^\d{6}$")

OTP_TTL_SECONDS = 300
RATE_LIMIT_SECONDS = 60

_FALLBACK_STORE: dict[str, tuple[str, float]] = {}


class SMSError(Exception):
    """Base error for SMS OTP operations."""


class InvalidPhoneError(SMSError):
    """Raised when the phone number is not a valid 11-digit mainland China mobile number."""


class InvalidPurposeError(SMSError):
    """Raised when the SMS purpose is unsupported."""


class SMSRateLimitError(SMSError):
    """Raised when an OTP request is sent within the 60-second cooldown window."""


class SMSProvider(ABC):
    """Abstract SMS delivery provider."""

    name: str = "base"

    @abstractmethod
    async def send_sms(self, phone: str, code: str, purpose: SMSPurpose) -> None:
        """Dispatch an OTP SMS message to the target phone number."""


class MockSMSProvider(SMSProvider):
    """Development/test SMS provider that logs OTP delivery without external network calls."""

    name = "mock"

    async def send_sms(self, phone: str, code: str, purpose: SMSPurpose) -> None:
        masked = f"{phone[:3]}****{phone[-4:]}"
        logger.info("MockSMSProvider dispatched OTP for purpose=%s phone=%s", purpose, masked)


class AliyunSMSProvider(SMSProvider):
    """Reserved adapter slot for Aliyun Dysmsapi integration."""

    name = "aliyun"

    async def send_sms(self, phone: str, code: str, purpose: SMSPurpose) -> None:
        raise NotImplementedError("Aliyun SMS provider is reserved; configure credentials to enable.")


class TencentSMSProvider(SMSProvider):
    """Reserved adapter slot for Tencent Cloud SMS integration."""

    name = "tencent"

    async def send_sms(self, phone: str, code: str, purpose: SMSPurpose) -> None:
        raise NotImplementedError("Tencent SMS provider is reserved; configure credentials to enable.")


def get_sms_provider(provider_name: str | None = None) -> SMSProvider:
    """Resolve the configured SMSProvider instance."""
    name = (provider_name or get_settings().SMS_PROVIDER or "mock").strip().lower()
    if name == "mock":
        return MockSMSProvider()
    if name == "aliyun":
        return AliyunSMSProvider()
    if name == "tencent":
        return TencentSMSProvider()
    logger.warning("Unknown SMS_PROVIDER=%s, falling back to mock provider", name)
    return MockSMSProvider()


def get_redis_client():
    """Proxy to cache_service.get_redis_client() so tests can monkeypatch either module."""
    return cache_service.get_redis_client()


def validate_phone(phone: str) -> str:
    """Validate and normalize an 11-digit mainland China phone number."""
    clean = (phone or "").strip()
    if not PHONE_REGEX.match(clean):
        raise InvalidPhoneError("请输入有效的 11 位中国大陆手机号")
    return clean


def _validate_purpose(purpose: str) -> SMSPurpose:
    clean = (purpose or "").strip().lower()
    if clean not in ("login", "register"):
        raise InvalidPurposeError("不支持的短信验证码用途")
    return clean  # type: ignore[return-value]


def _otp_key(purpose: SMSPurpose, phone: str) -> str:
    return f"sms:otp:{purpose}:{phone}"


def _rate_key(phone: str) -> str:
    return f"sms:rate:{phone}"


def _fallback_get(key: str) -> str | None:
    entry = _FALLBACK_STORE.get(key)
    if entry is None:
        return None
    val, expires_at = entry
    if time.monotonic() >= expires_at:
        _FALLBACK_STORE.pop(key, None)
        return None
    return val


def _fallback_setex(key: str, ttl: int, value: str) -> None:
    _FALLBACK_STORE[key] = (value, time.monotonic() + ttl)


def _fallback_delete(*keys: str) -> None:
    for key in keys:
        _FALLBACK_STORE.pop(key, None)


def clear_fallback_store() -> None:
    """Clear the in-process TTL fallback store (for test isolation)."""
    _FALLBACK_STORE.clear()


async def _redis_get(key: str) -> str | None:
    try:
        client = get_redis_client()
        return await client.get(key)
    except (aioredis.RedisError, OSError, ConnectionError, TimeoutError) as exc:
        logger.warning("Redis unavailable during SMS get (%s); using in-process TTL fallback", exc)
        return _fallback_get(key)


async def _redis_setex(key: str, ttl: int, value: str) -> None:
    try:
        client = get_redis_client()
        await client.setex(key, ttl, value)
    except (aioredis.RedisError, OSError, ConnectionError, TimeoutError) as exc:
        logger.warning("Redis unavailable during SMS setex (%s); using in-process TTL fallback", exc)
        _fallback_setex(key, ttl, value)


async def _redis_delete(*keys: str) -> None:
    try:
        client = get_redis_client()
        await client.delete(*keys)
    except (aioredis.RedisError, OSError, ConnectionError, TimeoutError) as exc:
        logger.warning("Redis unavailable during SMS delete (%s); using in-process TTL fallback", exc)
        _fallback_delete(*keys)


def generate_otp_code() -> str:
    """Generate a cryptographically secure 6-digit numeric OTP code."""
    return f"{secrets.randbelow(1_000_000):06d}"


async def send_otp(phone: str, purpose: str) -> dict[str, Any]:
    """Generate and send a 6-digit OTP with 60s rate-limit and 300s Redis TTL."""
    clean_phone = validate_phone(phone)
    clean_purpose = _validate_purpose(purpose)

    rate_key = _rate_key(clean_phone)
    if await _redis_get(rate_key) is not None:
        raise SMSRateLimitError("验证码发送过于频繁，请 60 秒后再试")

    code = generate_otp_code()
    provider = get_sms_provider()
    await provider.send_sms(clean_phone, code, clean_purpose)

    await _redis_setex(_otp_key(clean_purpose, clean_phone), OTP_TTL_SECONDS, code)
    await _redis_setex(rate_key, RATE_LIMIT_SECONDS, "1")

    settings = get_settings()
    return {
        "sent": True,
        "expires_in": OTP_TTL_SECONDS,
        "cooldown_seconds": RATE_LIMIT_SECONDS,
        "dev_code": code if settings.SMS_DEV_ECHO else None,
    }


async def verify_otp(phone: str, purpose: str, code: str) -> bool:
    """Verify a 6-digit OTP and delete it immediately upon success to prevent replay."""
    clean_phone = validate_phone(phone)
    clean_purpose = _validate_purpose(purpose)
    clean_code = (code or "").strip()
    if not OTP_REGEX.match(clean_code):
        return False

    otp_key = _otp_key(clean_purpose, clean_phone)
    stored = await _redis_get(otp_key)
    if stored is None:
        return False

    if not hmac.compare_digest(str(stored), clean_code):
        return False

    await _redis_delete(otp_key)
    return True
