# Chatwoot + Evolution API

Chatwoot es la bandeja de atención: los mensajes de WhatsApp llegan como conversaciones y los agentes
responden desde http://localhost:7402. Usa la integración **nativa** de Evolution.

> ¿En un servidor o sin la CLI? Ver [chatwoot-manual-servidor.md](chatwoot-manual-servidor.md).

```
WhatsApp ⇄ Evolution ──(API Chatwoot)──▶ Chatwoot   (mensajes entrantes)
               ▲                            │
               └──(webhook del inbox)───────┘       (respuestas de los agentes)
          └──webhook global──▶ app                   (tu lógica sigue recibiendo todo)
```

## Servicios

| Servicio | Qué es |
|---|---|
| `chatwoot` | Web + API en http://localhost:7402 |
| `chatwoot-sidekiq` | Procesa trabajos en segundo plano (envíos, webhooks) |
| `chatwoot-postgres` | Postgres propio con pgvector (Chatwoot lo exige) |
| `chatwoot-init` | Crea/migra la base de datos al arrancar y termina |

Redis es compartido (db 1 para Chatwoot), con contraseña.

## Puesta en marcha (una sola vez)

1. **Crear el administrador**: abre http://localhost:7402 y completa el formulario inicial
   (nombre, empresa, email, contraseña). ⚠️ El primero que entra se vuelve super admin; por eso
   Chatwoot solo escucha en `127.0.0.1`. El registro público queda desactivado.
2. **Account ID**: después de entrar, la URL es `http://localhost:7402/app/accounts/<ID>/...`.
3. **Token de API**: avatar (abajo a la izquierda) → **Configuración del perfil** → **Token de acceso** → copiar.
4. Ponlos en `.env`:
   ```
   CHATWOOT_ACCOUNT_ID=1
   CHATWOOT_API_TOKEN=<token>
   ```
5. Conecta la instancia:
   ```bash
   uv run evo chatwoot
   ```
   Evolution crea automáticamente el inbox **WhatsApp** (`CHATWOOT_INBOX_NAME`) en Chatwoot.
6. Envía un mensaje al número desde otro teléfono: debe aparecer en Chatwoot → Conversaciones.
   Responde desde ahí y llegará por WhatsApp.

Para otra instancia: `uv run evo -i ventas chatwoot`.

## Configuración aplicada (`set_chatwoot`)

- `reopenConversation: true` — reabre la conversación si el cliente vuelve a escribir.
- `ignoreJids: ["@g.us", "@broadcast"]` — no envía grupos ni estados a Chatwoot.
- `importContacts/importMessages: false` — no importa historial (requeriría dar a Evolution acceso
  directo a la base de datos de Chatwoot; ver `docs/seguridad.md`).
- `signMsg: false` — no antepone el nombre del agente al mensaje. Cámbialo en
  `EvolutionClient.set_chatwoot` si lo quieres.

## Problemas comunes

| Síntoma | Causa / solución |
|---|---|
| Los mensajes no llegan a Chatwoot | `uv run evo -i main list` y revisa `docker compose logs evolution-api \| grep -i chatwoot`. Token o account ID incorrectos → corrige `.env` y repite `uv run evo chatwoot` |
| Las respuestas del agente no llegan a WhatsApp | En Chatwoot → Ajustes → Bandejas → WhatsApp, el webhook debe ser `http://evolution-api:8080/chatwoot/webhook/main`. Revisa `docker compose logs chatwoot-sidekiq` |
| Se borraron los datos (`down -v`) | Repite la puesta en marcha (el admin y el token son nuevos) |
