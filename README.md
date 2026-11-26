# agent-with-whatsapp

Integración genérica con **Evolution API v2** + **Postgres** + **Redis**, lista para conectar tu lógica.

```
WhatsApp ⇄ Evolution API ──webhook──▶ app (FastAPI) ──▶ tus handlers
               │  ⇅ Chatwoot (agentes)
               │   ▲                     │
          Postgres  Redis ◀──────────────┘ (dedupe / estado)
```

## Arranque rápido

```bash
cp .env.example .env          # cambia las claves (openssl rand -hex 32)
docker compose up -d --build
uv run evo create             # opcional: la app ya la crea sola al arrancar
uv run evo qr                 # genera qr.png -> escanéalo en WhatsApp > Dispositivos vinculados
uv run evo state              # debe decir "open"
```

También puedes gestionar instancias desde el manager web: http://localhost:8080/manager (usa `EVOLUTION_API_KEY`).

La app crea la instancia automáticamente al arrancar si no existe (`AUTO_CREATE_INSTANCE`). Guía completa de instancias, QR y recuperación: [docs/instancias.md](docs/instancias.md).

Con `ECHO_ENABLED=true` la app responde "Eco: …" a cada mensaje: útil para probar el circuito completo.

## Servicios

| Servicio | Puerto | Notas |
|---|---|---|
| evolution-api | 8080 | Guarda instancias, mensajes, contactos y chats en Postgres (db `evolution`) y usa Redis como caché |
| postgres | 5432 | db `evolution` (Evolution) y db `agent` (libre para tu app, `DATABASE_URL`) |
| redis | 6379 | Con contraseña. db 6 = Evolution, db 1 = Chatwoot, db 0 = app |
| app | 8000 | `POST /webhook/evolution` (token), `POST /send/text` (header `X-API-Key`), `GET /health` |
| chatwoot | 3000 | Bandeja de atención (Postgres propio con pgvector + sidekiq) |

Todos los puertos escuchan solo en `127.0.0.1`.

## Documentación

- [docs/instancias.md](docs/instancias.md): instancias, QR y recuperación.
- [docs/chatwoot.md](docs/chatwoot.md): puesta en marcha de Chatwoot (local).
- [docs/chatwoot-manual-servidor.md](docs/chatwoot-manual-servidor.md): conexión manual Chatwoot ↔ Evolution en un servidor (panel, curl, URLs, checklist).
- [docs/seguridad.md](docs/seguridad.md): medidas aplicadas, verificación y riesgos residuales.

## Conectar tu lógica

Edita `src/agent_with_whatsapp/handlers.py`:

```python
@on_message
async def mi_agente(msg: IncomingMessage, ctx: Context) -> None:
    respuesta = await mi_llm(msg.text)
    await ctx.evolution.send_text(msg.remote_jid, respuesta, instance=msg.instance)

@on_event("connection.update")
async def estado(event: WebhookEvent, ctx: Context) -> None: ...
```

`IncomingMessage` trae `number`, `remote_jid`, `push_name`, `text`, `message_type`, `has_media`, `is_group`, `raw`, etc.
Los mensajes propios (`fromMe`) se ignoran y los duplicados se filtran en Redis.

Cliente (`EvolutionClient`): `send_text`, `send_media`, `send_audio`, `send_presence`, `mark_as_read`,
`get_media_base64`, `find_messages`, `create_instance`, `connect`, `connection_state`, `set_webhook`, `logout`,
`delete_instance` y `request()` para cualquier otro endpoint.

## Correr la app fuera de Docker (desarrollo)

```bash
docker compose up -d postgres redis evolution-api
# en .env: EVOLUTION_WEBHOOK_URL=http://host.docker.internal:8000/webhook/evolution?token=<WEBHOOK_SECRET>
docker compose up -d evolution-api   # para que tome el nuevo webhook
uv run agent-with-whatsapp           # uvicorn con reload en :8000
```

## Seguridad

- El webhook valida `?token=` contra `WEBHOOK_SECRET`.
- Cambia `EVOLUTION_API_KEY`, `POSTGRES_PASSWORD` y `WEBHOOK_SECRET` antes de exponer nada.
- En producción fija la versión de `EVOLUTION_IMAGE` en vez de `latest`.
