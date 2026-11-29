from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+asyncpg://ast:ast@postgres:5432/ast"
    redis_url: str = "redis://redis:6379/0"
    api_key: str = ""
    bootstrap_admin_telegram_id: int = 0
    enabled_providers: str = (
        "auto_ru,avito,drom,encar,mobile_de,iseecars,bobaedream,kufar,auto_ge,carsensor"
    )
    avito_browser_headless: bool = True
    avito_browser_executable_path: str | None = None
    avito_browser_action_timeout_ms: int = Field(default=12000, gt=0)
    mobile_api_username: str = ""
    mobile_api_password: str = ""
    mobile_enabled: bool = Field(
        default=False, validation_alias=AliasChoices("MOBILE_API_ENABLED", "MOBILE_ENABLED")
    )
    storage_path: str = "/data/documents"
    templates_path: str = "templates"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    company_contact: str = "AST Auto · demo@example.test"
    search_cache_ttl: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()
