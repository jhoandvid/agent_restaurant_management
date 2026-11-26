# Instancias de WhatsApp (Evolution API)

Una **instancia** es un número de WhatsApp vinculado a Evolution. La app usa la instancia definida en
`EVOLUTION_INSTANCE` del `.env` (por defecto `main`).

## Creación automática

Con `AUTO_CREATE_INSTANCE=true` (por defecto), al arrancar la app:

1. Espera a que Evolution esté disponible (reintenta ~1 minuto).
2. Si la instancia `EVOLUTION_INSTANCE` **no existe**, la crea.
3. Si ya existe, no hace nada.

Solo falta **escanear el QR** (ver abajo). En los logs de la app verás:

```
Instancia 'main' creada. Escanea el QR en http://localhost:8080/manager o con: uv run evo qr && open qr.png
```

```bash
docker compose logs app | grep Instancia
```

## Escanear el QR

**Panel web (recomendado; el QR se refresca solo)**

1. Abre http://localhost:8080/manager
2. Entra con el valor de `EVOLUTION_API_KEY` (`grep EVOLUTION_API_KEY .env`).
3. Abre la instancia → **Get QR Code**.
4. En el celular: **WhatsApp → Dispositivos vinculados → Vincular dispositivo** y escanea.

**Terminal**

```bash
uv run evo qr && open qr.png   # el QR caduca en ~40 s; si vence, repite el comando
uv run evo state               # "state": "open" = conectado
```

## Crear una instancia manualmente

**Terminal**

```bash
uv run evo create                    # crea EVOLUTION_INSTANCE
uv run evo -i ventas create          # otra instancia (otro número)
uv run evo -i ventas qr && open qr.png
```

**Panel web**: http://localhost:8080/manager → **Instance +**
- Name: igual a `EVOLUTION_INSTANCE` (la app usa ese nombre)
- Channel: `Baileys`
- Token: vacío (se genera solo)

**curl**

```bash
source .env
curl -X POST http://localhost:8080/instance/create \
  -H "apikey: $EVOLUTION_API_KEY" -H "Content-Type: application/json" \
  -d '{"instanceName":"main","qrcode":true,"integration":"WHATSAPP-BAILEYS"}'
```

El webhook no hay que configurarlo: es global (`docker-compose.yml`), así que toda instancia nueva
envía sus eventos a la app automáticamente.

## Reconectar / cambiar de número

| Situación | Qué hacer |
|---|---|
| El QR caducó | `uv run evo qr && open qr.png` (o **Get QR Code** en el panel) |
| Cambiar de número o forzar re-vinculación | `uv run evo logout` y luego escanear un QR nuevo |
| La instancia quedó trabada | `uv run evo delete && uv run evo create` y escanear |
| Se borraron los datos (`down -v`) | Reinicia la app (`docker compose restart app`) o `uv run evo create`, y escanea |

Comandos disponibles: `uv run evo create | qr | state | list | send <numero> <texto> | webhook <url> | logout | delete`
(todos aceptan `-i <instancia>`).

## Comandos de Docker y tus datos

| Comando | Efecto en los datos |
|---|---|
| `docker compose stop` / `start` | Se conservan |
| `docker compose down` / `up -d` | Se conservan (los contenedores se recrean) |
| `docker compose restart evolution-api` | Se conservan |
| `docker compose down -v` | ⚠️ **Borra todo**: instancias, sesión de WhatsApp, mensajes |

Tras un `down -v` la app recrea la instancia sola, pero **hay que volver a escanear el QR**.
