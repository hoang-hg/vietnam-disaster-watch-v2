"""Application configuration using Pydantic Settings."""

from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Build absolute path for .env file
# This file is in backend/app/core/config.py -> parent.parent.parent is backend/
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    # PostgreSQL database URL (required)
    # Alias validation to read from APP_DB_URL or DATABASE_URL
    app_db_url: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/viet_disaster",
        validation_alias=AliasChoices("APP_DB_URL", "DATABASE_URL"),
        description="PostgreSQL database URL. Format: postgresql://user:password@host:port/database",
    )

    @field_validator("app_db_url")
    @classmethod
    def validate_db_url(cls, v: str) -> str:
        """Validate that database URL is PostgreSQL."""
        if not v.startswith("postgresql"):
            raise ValueError(
                f"Database URL must be PostgreSQL. Got: {v[:30]}... "
                "Format: postgresql://user:password@host:port/database"
            )
        return v

    redis_url: str | None = Field(
        default=None,
        validation_alias="REDIS_URL",
        description="Redis URL for caching. Format: redis://host:port/db",
    )

    default_admin_password: str = Field(
        default="Admin@123456",
        validation_alias="DEFAULT_ADMIN_PASSWORD",
        description="Default password for admin accounts created on startup",
    )

    model_config = SettingsConfigDict(
        # Load from .env file in project root
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        # Case insensitive environment variable names
        case_sensitive=False,
        # Ignore extra fields from environment
        extra="ignore",
        # Allow reading from environment variables
        env_ignore_empty=True,
        # Validate on assignment
        validate_default=True,
    )

    # Auth - JWT Configuration
    secret_key: str = Field(
        default="dev_secret_key_change_me_in_production",
        validation_alias="SECRET_KEY",
        description="Secret key for JWT token signing. MUST be changed in production!",
    )

    algorithm: str = Field(default="HS256", description="JWT algorithm")

    access_token_expire_minutes: int = Field(
        default=60 * 24 * 7,  # 7 days
        description="JWT token expiration time in minutes",
    )

    # Crawler Configuration
    crawl_interval_minutes: int = Field(default=60, description="Default crawl interval in minutes")

    app_timezone: str = Field(default="Asia/Ho_Chi_Minh", description="Application timezone")

    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; VietDisasterBot/1.0)",
        description="Default user agent for HTTP requests",
    )

    # List of rotate user agents for crawler
    user_agents: list[str] = Field(
        default=[
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/121.0",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:109.0) Gecko/20100101 Firefox/121.0",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edge/120.0.0.0 Safari/537.36",
        ],
        description="List of user agents to rotate for crawler requests",
    )

    request_timeout_seconds: int = Field(
        default=15, ge=1, le=300, description="HTTP request timeout in seconds"
    )

    # Proxy list for rotation to avoid IP blacklisting
    # Format: ["http://user:pass@host:port", "http://host:port", ...]
    crawler_proxies: list[str] = Field(
        default=[],
        validation_alias="CRAWLER_PROXIES",
        description="List of proxy URLs for crawler (JSON format in env var)",
    )

    # Security & Admin
    # Store as comma-separated string, convert to set via property
    fixed_admin_emails_str: str = Field(
        default="admin@vdw.com,quantri@vdw.com,root@vdw.com",
        validation_alias="FIXED_ADMIN_EMAILS",
        description="Comma-separated list of admin emails (use fixed_admin_emails property to get as set)",
    )

    @property
    def fixed_admin_emails(self) -> set[str]:
        """Get fixed admin emails as a set."""
        if not self.fixed_admin_emails_str or self.fixed_admin_emails_str.strip() == "[]":
            return {"admin@vdw.com", "quantri@vdw.com", "root@vdw.com"}
        return {e.strip() for e in self.fixed_admin_emails_str.split(",") if e.strip()}

    # Separate secret for password resets (don't reuse JWT secret)
    admin_reset_secret: str = Field(
        default="dev_admin_reset_secret",
        validation_alias="ADMIN_RESET_SECRET",
        description="Secret key for admin password reset functionality",
    )

    # Frontend URL for SEO & Sharing
    frontend_url: str = Field(
        default="https://viet-disaster.vn",
        validation_alias="FRONTEND_URL",
        description="Frontend URL for CORS and sharing links",
    )

    # Logging Configuration
    log_level: str = Field(
        default="INFO",
        validation_alias="LOG_LEVEL",
        description="Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)",
    )

    log_file: str | None = Field(
        default=None,
        validation_alias="LOG_FILE",
        description="Path to log file (relative to project root). If None, only console logging.",
    )

    use_json_logging: bool = Field(
        default=True,
        validation_alias="USE_JSON_LOGGING",
        description="Whether to use JSON format for logs",
    )

    enable_file_logging: bool = Field(
        default=True,
        validation_alias="ENABLE_FILE_LOGGING",
        description="Whether to enable file logging",
    )


settings = Settings()
