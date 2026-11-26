# Seguridad

Revisión hecha el 2026-11-26 sobre Evolution API v2.3.8, Chatwoot v4.20.1 y la app.

## Medidas aplicadas y verificadas

| # | Medida | Cómo se verificó |
|---|---|---|
| 1 | Todos los puertos publicados escuchan solo en `127.0.0.1`; `chatwoot-postgres` no se publica | Conexión desde la IP de la red local a 3000/5432/6379/8000/8080: cerrados |
| 2 | Redis exige contraseña (`REDIS_PASSWORD`) | `redis-cli ping` sin clave → `NOAUTH` |
| 3 | `POST /send/text` exige header `X-API-Key: $APP_API_KEY` | Sin clave / clave errónea → 401 |
| 4 | El webhook exige `?token=$WEBHOOK_SECRET` (obligatorio, mínimo 24 caracteres; la app no arranca sin él) | Sin token / token erróneo → 401 |
| 5 | El token del webhook se oculta en los logs de acceso (`token=***`) | 0 apariciones del secreto en los logs |
| 6 | `/docs`, `/redoc` y `/openapi.json` desactivados; `/health` no expone errores internos | `/docs` → 404 |
| 7 | La app corre como usuario sin privilegios (`app`), no root | `id -un` → `app` |
| 8 | Evolution exige `apikey` global | `/instance/fetchInstances` sin clave → 401 |
| 9 | Chatwoot: registro público desactivado (`ENABLE_ACCOUNT_SIGNUP=false`) | `POST /api/v1/accounts` → 404 |
| 10 | Telemetría desactivada en Evolution (`TELEMETRY_ENABLED=false`) y Chatwoot (`DISABLE_TELEMETRY=true`) | Variables comprobadas en los contenedores |
| 11 | Imágenes con versión fija (no `latest`) | `.env`: `EVOLUTION_IMAGE`, `CHATWOOT_IMAGE` |
| 12 | Claves aleatorias largas para todo; `.env` con permisos `600` y fuera de git | `ls -l .env` → `-rw-------` |
| 13 | Chatwoot en su propio Postgres; Evolution **no** tiene acceso a esa base (importación desactivada) | `CHATWOOT_IMPORT_DATABASE_CONNECTION_URI` vacío |
| 14 | Eco automático desactivado (`ECHO_ENABLED=false`) | Variable comprobada en el contenedor |

## Riesgos residuales (aceptados, conócelos)

1. **`/chatwoot/webhook/<instancia>` de Evolution no tiene autenticación** (diseño de Evolution).
   Quien llegue al puerto 8080 puede hacerse pasar por Chatwoot y enviar mensajes desde tu número.
   Mitigación: el puerto solo escucha en `127.0.0.1` y en la red interna de docker. **No expongas
   el 8080 a internet** sin un proxy que bloquee `/chatwoot/webhook/` salvo desde Chatwoot.
2. **`SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true` en Chatwoot**: necesario para que Chatwoot llame a
   `evolution-api` en la red interna. Reduce su protección anti-SSRF (un admin de Chatwoot podría
   apuntar un webhook a servicios internos). Mitigación: solo usuarios de confianza en Chatwoot.
3. **El token de Chatwoot que usa Evolution es de un usuario** (con sus permisos). Si se filtra la
   base de datos de Evolution, se filtra ese token. Usa un usuario **agente** dedicado, no el super admin,
   si quieres limitarlo.
4. **Evolution no es la API oficial de WhatsApp**: riesgo de bloqueo del número ante spam o envíos masivos.
5. **Tráfico sin TLS** dentro de la máquina (HTTP en localhost / red docker). Aceptable en local;
   en un servidor pon un proxy inverso con HTTPS (Caddy, Traefik, Nginx) delante de Chatwoot.
6. La app y Evolution comparten el usuario de Postgres (superusuario). La app aún no usa la BD; cuando
   lo haga, crea un usuario propio con permisos solo sobre la base `agent`.

## Si vas a desplegar en un servidor

- Pon HTTPS (proxy inverso) delante de Chatwoot y, si hace falta, de la app (`/webhook/evolution`).
- No publiques 5432, 6379 ni 8080. Usa firewall (solo 443 abierto).
- Cambia `CHATWOOT_FRONTEND_URL` al dominio con `https://` y pon `FORCE_SSL=true`.
- Rota todas las claves del `.env` (no reutilices las de desarrollo).
- Copias de seguridad de los volúmenes `postgres_data`, `chatwoot_postgres_data` y `evolution_instances`.
