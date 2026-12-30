from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .channels import TELEGRAM


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---------------- Evolution ----------------
    evolution_base_url: str = "http://localhost:7401"
    evolution_api_key: str
    evolution_instance: str = "main"
    # Crea la instancia EVOLUTION_INSTANCE al arrancar la app si no existe
    auto_create_instance: bool = True

    # ---------------- Telegram ----------------
    # Token de @BotFather. Vacío = canal desactivado
    telegram_bot_token: str = Field(default="", repr=False)
    # Si se define, el bot SOLO responde a estos usuarios (ids separados por coma; salen en los logs al escribirle)
    telegram_allowed_ids: str = ""

    # ---------------- Seguridad (obligatorias) ----------------
    webhook_secret: str = Field(min_length=24)
    app_api_key: str = Field(min_length=24)

    # ---------------- Web del restaurante ----------------
    restaurant_name: str = "Mi restaurante"

    # Chat de pedidos de la página: auto | claude | personal | guided | none | "paquete.modulo:Clase"
    # auto = claude si hay ANTHROPIC_API_KEY; si no, guided (sin IA)
    web_agent: str = "auto"
    # Mensajes al día que puede atender Claude en la web (es pública y cada uno cuesta). Después responde guided
    web_chat_daily_limit: int = 500

    # ---------------- Infra ----------------
    redis_url: str = "redis://localhost:7479/0"
    database_url: str = ""
    log_level: str = "INFO"

    # ---------------- Agente ----------------
    # generic | none | echo | guided | personal | claude | "paquete.modulo:Clase" (tu propio agente)
    agent: str = "generic"
    # Mensaje del agente "generic" y respaldo si otro agente no devuelve nada o falla
    agent_generic_message: str = (
        "¡Hola! Gracias por escribirnos 🙌 Recibimos tu mensaje y en breve te respondemos."
    )
    # El agente "generic" responde como máximo una vez cada N horas por chat
    agent_generic_cooldown_hours: float = 12.0
    anthropic_api_key: str = Field(default="", repr=False)
    # Token de tu suscripción (claude setup-token): solo para el agente "personal", solo para pruebas tuyas
    claude_code_oauth_token: str = Field(default="", repr=False)
    agent_model: str = "claude-opus-5-5"
    # low | medium | high | xhigh | max (chat suele ir bien en low/medium)
    agent_effort: str = "medium"
    agent_max_tokens: int = 4096
    agent_system_prompt_file: str = "prompts/system.md"
    # Espera tras el último mensaje antes de responder (agrupa mensajes seguidos)
    agent_debounce_seconds: float = 4.0
    # Mensajes previos que recibe el agente como contexto
    agent_history_limit: int = 30
    # Si se define, el bot SOLO responde a estos números (coma). Útil para pruebas.
    agent_allowed_numbers: str = ""
    agent_reply_groups: bool = False
    agent_max_concurrency: int = 10
    agent_max_retries: int = 3

    # ---------------- Traspaso a humano ----------------
    # Horas que el bot queda en silencio en un chat tras intervenir un humano
    handoff_ttl_hours: float = 24.0
    # Si nadie del equipo le responde al cliente en estos minutos, el bot retoma el chat. 0 = nunca
    human_reply_minutes: float = Field(default=10, ge=0)
    handoff_message: str = "Te comunico con un asesor. En breve te responde 🙌"
    chatwoot_handoff_label: str = "humano"

    # ---------------- Saturación del bot ----------------
    # Más de N mensajes en la ventana, o N fuera de tema en una hora, ponen al bot en pausa en ese chat. 0 = desactivado
    spam_max_messages: int = Field(default=12, ge=0)
    spam_window_seconds: int = Field(default=60, ge=1)
    spam_max_off_topic: int = Field(default=3, ge=0)
    # Primera pausa; cada reincidencia suma otro tanto (5, 10, 15…), hasta 60 minutos
    spam_pause_minutes: int = Field(default=5, ge=1)

    # ---------------- Chatwoot ----------------
    chatwoot_url_internal: str = "http://chatwoot:3000"
    chatwoot_account_id: str = ""
    chatwoot_api_token: str = ""
    chatwoot_inbox_name: str = "WhatsApp"
    # URL con la que Chatwoot llama a esta app (para reactivar el bot al resolver)
    app_url_internal: str = "http://app:8000"

    @property
    def allowed_numbers(self) -> set[str]:
        return {n.strip().lstrip("+") for n in self.agent_allowed_numbers.split(",") if n.strip()}

    @property
    def telegram_ids(self) -> set[str]:
        return {n.strip() for n in self.telegram_allowed_ids.split(",") if n.strip()}

    def allowed(self, instance: str) -> set[str]:
        """A quiénes responde el bot en ese canal; vacío = a todos."""
        return self.telegram_ids if instance == TELEGRAM else self.allowed_numbers

    @property
    def chatwoot_enabled(self) -> bool:
        return bool(self.chatwoot_account_id and self.chatwoot_api_token)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
