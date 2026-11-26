from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    evolution_base_url: str = "http://localhost:8080"
    evolution_api_key: str
    evolution_instance: str = "main"

    # Obligatorias: la app no arranca sin ellas
    webhook_secret: str = Field(min_length=24)
    app_api_key: str = Field(min_length=24)

    redis_url: str = "redis://localhost:6379/0"
    database_url: str = ""

    # Crea la instancia EVOLUTION_INSTANCE al arrancar la app si no existe
    auto_create_instance: bool = True

    echo_enabled: bool = False

    # Chatwoot (integración nativa de Evolution)
    chatwoot_url_internal: str = "http://chatwoot:3000"
    chatwoot_account_id: str = ""
    chatwoot_api_token: str = ""
    chatwoot_inbox_name: str = "WhatsApp"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
