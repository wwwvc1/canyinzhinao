from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class MCPSettings(BaseSettings):
    """Settings for the isolated read-only MCP Server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3307
    MYSQL_DATABASE: str = "catering_ops"
    # Physically isolated: MCP Server ONLY holds read-only database credentials.
    MYSQL_RO_USER: str = "catering_ro"
    MYSQL_RO_PASSWORD: str = ""

    REDIS_URL: str = "redis://127.0.0.1:6380/0"

    MCP_SERVER_HOST: str = "0.0.0.0"
    MCP_SERVER_PORT: int = 8001
    MCP_CONTEXT_HMAC_SECRET: str = "dev_hmac_secret_change_in_production"

    MAX_ROWS: int = 200

    @property
    def mysql_ro_dsn(self) -> str:
        pwd = quote_plus(self.MYSQL_RO_PASSWORD)
        return (
            f"mysql+aiomysql://{self.MYSQL_RO_USER}:{pwd}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}?charset=utf8mb4"
        )


@lru_cache(maxsize=1)
def get_mcp_settings() -> MCPSettings:
    return MCPSettings()
