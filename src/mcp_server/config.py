"""Application settings loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

RoleType = Literal["support", "finance", "admin"]


class Settings(BaseSettings):
    """Runtime settings for the Enterprise MCP Server."""

    database_url: str = ""
    sqlite_fallback_path: str = "enterprise_erp.db"
    mcp_user_role: RoleType = "admin"
    max_sql_rows: int = 100
    audit_log_path: str = "audit_logs/mcp_audit.jsonl"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def get_settings() -> Settings:
    """Instantiate fresh settings from environment (supports dynamic role overrides in tests)."""
    return Settings()
