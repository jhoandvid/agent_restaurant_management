# Conectar Chatwoot con Evolution API manualmente (servidor)

Guía para configurar la integración **a mano** en un servidor, sin depender de `uv run evo chatwoot`.
Para el entorno local ver [chatwoot.md](chatwoot.md); para seguridad ver [seguridad.md](seguridad.md).

---

## 0. Antes de empezar: qué URL va en cada lado

La integración tiene **dos direcciones**, y cada una usa una URL distinta. Es el error más común.

```
            (1) URL de Chatwoot                     (2) URL del webhook
Evolution ─────────────────────────▶ Chatwoot ─────────────────────────▶ Evolution
 envía los mensajes entrantes               envía las respuestas de los agentes
```

| | (1) `url` en Evolution (cómo Evolution llega a Chatwoot) | (2) Webhook del inbox (cómo Chatwoot llega a Evolution) |
|---|---|---|
| **Escenario A**: mismo servidor y mismo `docker compose` | `http://chatwoot:3000` | `http://evolution-api:8080/chatwoot/webhook/<instancia>` |
| **Escenario B**: servidores o composes distintos | `https://chat.tudominio.com` | `https://evo.tudominio.com/chatwoot/webhook/<instancia>` |

- El webhook (2) lo arma Evolution con `SERVER_URL` + `/chatwoot/webhook/<instancia>`. Por eso
  **`SERVER_URL` debe ser una URL que Chatwoot pueda alcanzar**:
  - Escenario A: `SERVER_URL=http://evolution-api:8080`
  - Escenario B: `SERVER_URL=https://evo.tudominio.com`
- **Nunca** uses `localhost` en ninguno de los dos lados: dentro de un contenedor `localhost` es el
  propio contenedor.
- Escenario A: Chatwoot bloquea por defecto webhooks a IPs privadas (anti-SSRF). Necesita
  `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true` en Chatwoot (web **y** sidekiq).
  Escenario B: no hace falta (las URLs son públicas); déjalo en `false`.

### Variables de Evolution necesarias

```env
SERVER_URL=...                      # ver tabla anterior
CHATWOOT_ENABLED=true
CHATWOOT_MESSAGE_READ=true
CHATWOOT_MESSAGE_DELETE=true
CHATWOOT_BOT_CONTACT=true
CHATWOOT_IMPORT_DATABASE_CONNECTION_URI=   # vacío = sin importar historial (recomendado)
```

Si cambias `SERVER_URL` después de crear el inbox, el webhook del inbox **no** se actualiza solo:
corrígelo a mano (paso 4) o vuelve a guardar la integración.

---

## 1. Crear el administrador de Chatwoot

1. Abre `https://chat.tudominio.com` (o `http://localhost:7402`).
2. Completa el formulario inicial. **El primero que entra queda como super admin**: hazlo
   inmediatamente después de levantar Chatwoot, antes de exponerlo.
3. Guarda la contraseña en un gestor de contraseñas.
4. Verifica que en Chatwoot esté `ENABLE_ACCOUNT_SIGNUP=false`.

## 2. Obtener Account ID y token

**Recomendado: usar un usuario agente dedicado** (no el super admin), así el token que guarda
Evolution tiene menos permisos:

1. Ajustes → **Agentes** → **Añadir agente** (p. ej. `evolution@tudominio.com`, rol *Agente*).
2. Acepta la invitación / define su contraseña e inicia sesión con ese usuario.
3. Asígnalo a la bandeja después de crearla (paso 3) en Ajustes → Bandejas → WhatsApp → Colaboradores.

> Con autoCreate, la bandeja la crea Evolution con este token; un *Agente* no puede crear bandejas.
> Opciones: usar temporalmente el token del admin para crearla y luego cambiar al del agente
> (paso 3 de nuevo con el nuevo token y `autoCreate: false`), o crear la bandeja manualmente (paso 4).

**Datos a copiar:**

- **Account ID**: en la URL tras iniciar sesión, `.../app/accounts/<ID>/dashboard`.
- **Token**: avatar (abajo a la izquierda) → **Configuración del perfil** → **Token de acceso** → Copiar.

## 3. Activar la integración en Evolution

Elige **una** opción.

### Opción A — Panel de Evolution (`/manager`)

1. `https://evo.tudominio.com/manager` → inicia sesión con `AUTHENTICATION_API_KEY`.
2. Instancia → **Integraciones** → **Chatwoot**.
3. Campos:

| Campo | Valor |
|---|---|
| Enabled | ✅ |
| URL | `http://chatwoot:3000` (A) o `https://chat.tudominio.com` (B) |
| Account ID | el del paso 2 |
| Token | el del paso 2 |
| Name Inbox | `WhatsApp` |
| Sign messages | ❌ (✅ si quieres que el mensaje lleve el nombre del agente) |
| Reopen conversation | ✅ |
| Conversation pending | ❌ |
| Import contacts / messages | ❌ |
| Auto create | ✅ (crea la bandeja en Chatwoot) |
| Ignore JIDs | `@g.us`, `@broadcast` (no enviar grupos ni estados) |

4. Guardar.

### Opción B — `curl`

```bash
EVO_URL=https://evo.tudominio.com        # o http://localhost:7401 desde el propio servidor
EVO_KEY=<AUTHENTICATION_API_KEY>
INSTANCE=main

curl -X POST "$EVO_URL/chatwoot/set/$INSTANCE" \
  -H "apikey: $EVO_KEY" -H "Content-Type: application/json" \
  -d '{
    "enabled": true,
    "url": "http://chatwoot:3000",
    "accountId": "<ACCOUNT_ID>",
    "token": "<TOKEN>",
    "nameInbox": "WhatsApp",
    "signMsg": false,
    "reopenConversation": true,
    "conversationPending": false,
    "mergeBrazilContacts": false,
    "importContacts": false,
    "importMessages": false,
    "daysLimitImportMessages": 0,
    "autoCreate": true,
    "ignoreJids": ["@g.us", "@broadcast"]
  }'
```

La respuesta incluye `"webhook_url"`: es la URL que quedó en el inbox. Revisa que Chatwoot pueda
alcanzarla.

Consultar la configuración actual:

```bash
curl -s "$EVO_URL/chatwoot/find/$INSTANCE" -H "apikey: $EVO_KEY"
```

> Desactivar: mismo `POST` con `"enabled": false`.

### Opción C — CLI del proyecto (si el código está en el servidor)

```bash
# .env: CHATWOOT_ACCOUNT_ID, CHATWOOT_API_TOKEN, CHATWOOT_INBOX_NAME
uv run evo chatwoot            # usa url http://chatwoot:3000 (escenario A)
```

Para el escenario B define `CHATWOOT_URL_INTERNAL=https://chat.tudominio.com` en `.env`.

## 4. (Solo sin autoCreate) Crear la bandeja a mano en Chatwoot

1. Ajustes → **Bandejas de entrada** → **Añadir bandeja** → **API**.
2. Nombre: exactamente el mismo que `nameInbox` (`WhatsApp`).
3. **URL del webhook**: `<SERVER_URL>/chatwoot/webhook/<instancia>`
   (p. ej. `http://evolution-api:8080/chatwoot/webhook/main`).
4. Añade los agentes que atenderán.
5. En Evolution guarda la integración con `"autoCreate": false`.

También sirve para **corregir** el webhook de una bandeja ya creada: Ajustes → Bandejas → WhatsApp →
Configuración → URL del webhook.

## 5. Verificación (checklist)

- [ ] `GET /chatwoot/find/<instancia>` devuelve `"enabled": true` y el `webhook_url` correcto.
- [ ] En Chatwoot existe la bandeja **WhatsApp** de tipo API con ese webhook.
- [ ] Desde el contenedor de Chatwoot se alcanza Evolution:
      ```bash
      docker compose exec chatwoot wget -qO- -T5 http://evolution-api:8080 | head -c 80
      ```
- [ ] Desde el contenedor de Evolution se alcanza Chatwoot:
      ```bash
      docker compose exec evolution-api wget -qO- -T5 http://chatwoot:3000/api | head -c 80
      ```
- [ ] Mensaje desde otro teléfono → aparece en Chatwoot → Conversaciones.
- [ ] Respuesta desde Chatwoot → llega al teléfono.

## 6. Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| Los mensajes no llegan a Chatwoot | `url` de Chatwoot incorrecta (p. ej. `localhost`), token o Account ID erróneos | Revisa con `/chatwoot/find`; `docker compose logs evolution-api \| grep -i chatwoot` |
| Error 401 al guardar | Token inválido o de otra cuenta | Copia de nuevo el token; confirma el Account ID en la URL |
| No se crea la bandeja | `autoCreate` desactivado, o el token es de un *Agente* | Usa token de admin para crearla, o paso 4 |
| Respuestas del agente no llegan a WhatsApp | Webhook del inbox inalcanzable (`SERVER_URL` mal) | Corrige el webhook (paso 4) y `SERVER_URL` |
| Igual, y en sidekiq aparece un error de red privada / SafeFetch | Falta `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true` (escenario A) | Añádelo a `chatwoot` **y** `chatwoot-sidekiq` y reinicia |
| Mensajes duplicados en Chatwoot | Dos instancias apuntando a la misma bandeja | Un `nameInbox` distinto por instancia |
| Llegan grupos | Falta `@g.us` en `ignoreJids` | Vuelve a guardar la integración |

Logs útiles:

```bash
docker compose logs -f evolution-api | grep -i chatwoot
docker compose logs -f chatwoot-sidekiq
```

## 7. Olvidé la contraseña de Chatwoot

No hace falta borrar nada:

```bash
docker compose exec chatwoot bundle exec rails runner '
  u = User.find_by!(email: "tu@email.com")
  u.update!(password: "NuevaClave#2026", password_confirmation: "NuevaClave#2026")
  puts "ok"'
```

La clave debe tener mayúscula, minúscula, número y carácter especial.

Si el token se filtró: Configuración del perfil → **Token de acceso** → *Reset*, y vuelve a guardar
la integración en Evolution con el token nuevo (paso 3).

## 8. Seguridad en servidor

- **HTTPS** delante de Chatwoot (y de Evolution si está en otro servidor) con un proxy inverso.
- **No publiques** Postgres (5432), Redis (6379) ni, en el escenario A, Evolution (8080).
- `/chatwoot/webhook/<instancia>` de Evolution **no tiene autenticación**: quien llegue a él puede
  enviar mensajes desde tu número. En el escenario B restríngelo a la IP del servidor de Chatwoot.
  Ejemplo con Caddy:

  ```caddyfile
  evo.tudominio.com {
      @chatwoot_webhook path /chatwoot/webhook/*
      handle @chatwoot_webhook {
          @not_chatwoot not remote_ip <IP_DEL_SERVIDOR_CHATWOOT>
          respond @not_chatwoot 403
          reverse_proxy evolution-api:8080
      }
      # El panel /manager solo desde tu IP (opcional pero recomendado)
      @manager path /manager*
      handle @manager {
          @not_admin not remote_ip <TU_IP>
          respond @not_admin 403
          reverse_proxy evolution-api:8080
      }
      reverse_proxy evolution-api:8080
  }

  chat.tudominio.com {
      reverse_proxy chatwoot:3000
  }
  ```

- En Chatwoot: `FRONTEND_URL=https://chat.tudominio.com`, `FORCE_SSL=true`,
  `ENABLE_ACCOUNT_SIGNUP=false`, `DISABLE_TELEMETRY=true`.
- En Evolution: `TELEMETRY_ENABLED=false`, `AUTHENTICATION_API_KEY` larga y aleatoria.
- Claves nuevas en el servidor (no reutilices las de desarrollo): `openssl rand -hex 32`.
