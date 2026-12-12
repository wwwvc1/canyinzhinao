from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM OpenAI-Compatible Configuration
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://api.openai.com/v1"
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_TEMPERATURE: float = 0.1

    # Fallback OpenAI-Compatible LLM
    LLM_FALLBACK_API_KEY: str = ""
    LLM_FALLBACK_BASE_URL: str = "https://api.openai.com/v1"
    LLM_FALLBACK_MODEL: str = "gpt-4o-mini"

    # MySQL 8
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3307
    MYSQL_DATABASE: str = "catering_ops"
    MYSQL_ROOT_PASSWORD: str = ""
    MYSQL_RW_USER: str = "catering_rw"
    MYSQL_RW_PASSWORD: str = ""
    MYSQL_RO_USER: str = "catering_ro"
    MYSQL_RO_PASSWORD: str = ""

    # Redis 8
    REDIS_URL: str = "redis://127.0.0.1:6380/0"

    # MCP Server
    MCP_SERVER_HOST: str = "0.0.0.0"
    MCP_SERVER_PORT: int = 8001
    MCP_SERVER_URL: str = "http://127.0.0.1:8001/mcp"
    MCP_CONTEXT_HMAC_SECRET: str = "dev_hmac_secret_change_in_production"

    # FastAPI Gateway & Auth
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8000
    JWT_SECRET_KEY: str = "dev_jwt_secret_change_in_production"
    JWT_EXPIRE_MINUTES: int = 720
    SSE_HEARTBEAT_SECONDS: int = 15

    # DingTalk & Feishu Bot Reserved Integration Config
    DINGTALK_APP_SECRET: str = ""
    DINGTALK_WEBHOOK_URL: str = ""
    FEISHU_VERIFICATION_TOKEN: str = ""
    FEISHU_ENCRYPT_KEY: str = ""
    FEISHU_APP_ID: str = ""
    FEISHU_APP_SECRET: str = ""

    # SMS OTP Verification Configuration
    SMS_PROVIDER: str = "mock"
    SMS_DEV_ECHO: bool = True

    @property
    def mysql_rw_dsn(self) -> str:
        pwd = quote_plus(self.MYSQL_RW_PASSWORD)
        return (
            f"mysql+aiomysql://{self.MYSQL_RW_USER}:{pwd}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}?charset=utf8mb4"
        )

    @property
    def mysql_ro_dsn(self) -> str:
        pwd = quote_plus(self.MYSQL_RO_PASSWORD)
        return (
            f"mysql+aiomysql://{self.MYSQL_RO_USER}:{pwd}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}?charset=utf8mb4"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
