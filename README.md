# agent-with-whatsapp

Plantilla para montar rápido un **agente de WhatsApp** con **Evolution API v2**, **Chatwoot**, **Postgres** y **Redis**.
Conectas tu agente implementando un método; la plantilla se encarga de la cola, la memoria, el traspaso a humanos y la seguridad.

```
WhatsApp ⇄ Evolution API ──webhook──▶ app ──▶ cola (Redis) ──▶ tu Agent ──▶ respuesta
               ⇅                       │                          │
            Chatwoot  (asesores)       └── historial (Postgres) ◀─┘
               └── al responder un asesor, el bot se calla en ese chat
```

## Arranque rápido

```bash
make setup     # genera .env con claves aleatorias y levanta todo
make qr        # vincula WhatsApp (o http://localhost:7401/manager)
```

Luego, en `.env`:

```env
AGENT=generic                         # por defecto: mensaje fijo (AGENT_GENERIC_MESSAGE)
# AGENT=claude + ANTHROPIC_API_KEY     # para un agente con IA
# AGENT_ALLOWED_NUMBERS=57300xxxxxxx  # opcional: vacío = responde a todos los números
```

y `make restart-app`. `make help` lista todos los comandos.

## Conectar tu agente

```python
# mi_agente.py
from agent_with_whatsapp.agents import Reply, Turn

class MiAgente:
    def __init__(self, settings): ...

    async def reply(self, turn: Turn) -> Reply:
        # turn.text = mensajes nuevos (agrupados) · turn.history = conversación previa
        return Reply(text="¡Hola!")            # o Reply(handoff=True) para pasar a un humano
```

`AGENT=mi_agente:MiAgente` en `.env`. Detalles, el agente Claude incluido y cómo funciona el traspaso:
**[docs/agentes.md](docs/agentes.md)**.

## Servicios

| Servicio | Puerto | Notas |
|---|---|---|
| app | 7400 | Carta web (`/`), panel (`/panel`), API (`/api`), webhooks (token), `/send/text` y `/handoff` (header `X-API-Key`), `/health` |
| evolution-api | 7401 | Conexión con WhatsApp; panel en `/manager` |
| chatwoot | 7402 | Bandeja de atención para asesores (Postgres propio con pgvector + sidekiq) |
| postgres | 7432 | db `evolution` (Evolution) y db `agent` (historial de la app) |
| redis | 7479 | Con contraseña. db 0 = app (cola, traspasos), db 1 = Chatwoot, db 6 = Evolution |

Todos los puertos escuchan solo en `127.0.0.1`.

## Documentación

- [docs/web.md](docs/web.md): carta web, panel de pedidos y productos, y su API.
- [docs/telegram.md](docs/telegram.md): conectar un bot de Telegram.
- [docs/agentes.md](docs/agentes.md): conectar agentes, memoria, agrupación de mensajes, traspaso a humanos.
- [docs/instancias.md](docs/instancias.md): instancias, QR y recuperación.
- [docs/chatwoot.md](docs/chatwoot.md): puesta en marcha de Chatwoot (local).
- [docs/chatwoot-manual-servidor.md](docs/chatwoot-manual-servidor.md): conexión manual Chatwoot ↔ Evolution en un servidor.
- [docs/seguridad.md](docs/seguridad.md): medidas aplicadas, verificación y riesgos residuales.

## Lógica adicional (sin agente)

Para reaccionar a eventos (CRM, analítica, notificaciones) registra handlers en `src/agent_with_whatsapp/handlers.py`:

```python
@on_message
async def guardar_en_crm(msg: IncomingMessage, ctx: Context) -> None: ...

@on_event("connection.update")
async def estado(event: WebhookEvent, ctx: Context) -> None: ...
```

Cliente de Evolution (`ctx.evolution`): `send_text`, `send_media`, `send_audio`, `send_presence`, `mark_as_read`,
`get_media_base64`, `find_messages`, `create_instance`, `connect`, `connection_state`, `set_webhook`, `set_chatwoot`,
`logout`, `delete_instance` y `request()` para cualquier otro endpoint.

## Desarrollo

```bash
make test                            # pruebas (no necesitan Docker)
docker compose up -d postgres redis evolution-api
uv run agent-with-whatsapp           # app local con recarga en :7400
# para que Evolution le envíe eventos: EVOLUTION_WEBHOOK_URL=http://host.docker.internal:7400/webhook/evolution?token=${WEBHOOK_SECRET}
```
