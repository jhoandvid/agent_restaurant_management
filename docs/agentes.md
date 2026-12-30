# Agentes

Cómo conectar un agente, qué hace la plantilla por ti y cómo funciona el traspaso a humanos.

## Activar un agente

En `.env` y luego `make restart-app`:

| `AGENT=` | Qué hace |
|---|---|
| `generic` | **Por defecto.** Responde `AGENT_GENERIC_MESSAGE`, como máximo una vez cada `AGENT_GENERIC_COOLDOWN_HOURS` (12 h) por chat. |
| `none` | Sin respuesta. Solo se reciben y registran eventos. |
| `guided` | Toma pedidos con preguntas, sin IA ni costo (es también el chat de la web, ver [web.md](web.md)). |
| `personal` | Claude con tu suscripción, solo para pruebas tuyas. Exige un único número, el tuyo, en `AGENT_ALLOWED_NUMBERS`. Para clientes usa `claude` con API key. |
| `echo` | Prueba: repite lo que recibe. Escribe *humano* para probar el traspaso. |
| `claude` | Agente con Claude. Requiere `ANTHROPIC_API_KEY`. |
| `paquete.modulo:Clase` | Tu propio agente. |

Por defecto el bot responde a **todos los números** (excepto grupos). Si quieres limitarlo, por ejemplo mientras pruebas:

```env
AGENT_ALLOWED_NUMBERS=573001234567,573009876543
```

## Escribir tu propio agente

```python
# src/mi_agente.py  (o cualquier módulo importable)
from agent_with_whatsapp.agents import Reply, Turn
from agent_with_whatsapp.config import Settings


class MiAgente:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings          # todas las variables del .env

    async def reply(self, turn: Turn) -> Reply | None:
        if "precio" in turn.text.lower():
            return Reply(text="Nuestros planes empiezan en $10.")
        if "asesor" in turn.text.lower():
            return Reply(handoff=True, handoff_reason="Pidió un asesor")
        return None                        # no responder
```

```env
AGENT=mi_agente:MiAgente
```

Con Docker, el módulo debe estar dentro de `src/` (se copia a la imagen). Puede usar cualquier
librería o proveedor: añádela con `uv add <paquete>`.

### Lo que recibe: `Turn`

| Campo | Contenido |
|---|---|
| `turn.text` | Mensajes nuevos unidos por saltos de línea. Adjuntos sin texto aparecen como `[audioMessage]`, `[imageMessage]`… |
| `turn.messages` | Los `IncomingMessage` originales (`message_id`, `has_media`, `message_type`, `push_name`, …) |
| `turn.history` | Conversación previa (`HistoryItem(role, content, created_at)`), roles `user`, `assistant` y `human` (asesor) |
| `turn.number` / `turn.contact_name` | Número y nombre de WhatsApp del cliente |
| `turn.customer` / `turn.orders` | Ficha del cliente (nombre, dirección, total de pedidos) y sus 3 últimos pedidos |
| `turn.desk` | Mesa de pedidos: `menu()`, `cart()`, `set_quantity()`, `save_customer()`, `place()`, `orders()`, `cancel()`. Con `send_menu = True` la respuesta lleva la carta en PDF |
| `turn.chat_id` / `turn.instance` | Identificadores del chat y de la instancia |

Para descargar un adjunto: `await ctx.evolution.get_media_base64(msg.message_id, instance)` (pásale el
cliente de Evolution a tu agente si lo necesitas).

### Lo que devuelve: `Reply`

| Campo | Efecto |
|---|---|
| `text` | Se envía al cliente (con indicador de "escribiendo…") y se guarda en el historial. |
| `handoff=True` | El bot deja de responder en ese chat; si hay Chatwoot, la conversación se etiqueta `humano`, se abre y recibe una nota privada con `handoff_reason`. Si no hay `text`, se envía `HANDOFF_MESSAGE`. |
| `case_kind`, `order_number` | Con `handoff=True`: tipo de caso en `/panel/conversaciones` (`cancelacion`, `cambio`, `reclamo` o `humano`) y su pedido. |
| `customer=CustomerData(name=…, address=…)` | Se guarda en la ficha del cliente. Los campos vacíos no borran nada. |
| `None` | No se responde (el mensaje igual queda en el historial). |

**Respaldo:** si el agente falla en todos los reintentos, se envía `AGENT_GENERIC_MESSAGE` para que el
cliente no quede sin respuesta. El agente Claude también lo envía si el modelo no devuelve texto.

## Agente Claude incluido

`AGENT=claude` usa la Messages API (`claude-opus-5-5` por defecto) con:

- **Prompt** en `prompts/system.md` (edítalo y `docker compose restart app`, no requiere reconstruir). Ahí
  están el tono, las situaciones típicas y los datos del restaurante. No afecta al agente `guided`: sus textos son fijos y
  están en `agents/guided.py`.
- **Memoria**: recibe los últimos `AGENT_HISTORY_LIMIT` mensajes del chat.
- **Herramienta `transfer_to_human`**: Claude decide cuándo pasar a un asesor (pedido del cliente, enojo,
  pagos/reclamos…) y escribe el mensaje de aviso.
- **Herramientas de pedidos** (`agents/order_tools.py`): `get_menu`, `send_menu`, `update_cart`, `calculate_total`, `show_total`, `save_customer`, `place_order`,
  `get_orders` y `cancel_order`. Claude recibe la ficha, el carrito y los últimos pedidos: si ya hay dirección, pregunta si
  se lo envía ahí. Los precios, el total confirmado y qué se puede cancelar los valida el código, no el modelo.
- **Totales**: el modelo no hace cuentas. `calculate_total` responde cuánto valdría algo y `show_total` hace que el código
  escriba el desglose al final del mensaje. `place_order` no recibe ningún total: solo crea el pedido si el carrito y los
  precios son iguales a los del último desglose que se le mostró al cliente.
- **Respaldo ante rechazos**: si el modelo rechaza una solicitud, la API reintenta con el modelo de respaldo
  recomendado (`fallbacks: "default"`); si aun así la rechaza, se pasa a un humano.
- **Caché de prompt** para abaratar los mensajes repetidos del historial.

| Variable | Por defecto | Para qué |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Clave de https://console.anthropic.com |
| `AGENT_MODEL` | `claude-opus-5-5` | Modelo (p. ej. `claude-sonnet-5-5` o `claude-haiku-5-5` si buscas menor costo) |
| `AGENT_EFFORT` | `medium` | `low` suele bastar para chat; súbelo si las respuestas necesitan más razonamiento |
| `AGENT_SYSTEM_PROMPT_FILE` | `prompts/system.md` | Ruta del prompt |

El código está en `src/agent_with_whatsapp/agents/claude.py`: úsalo como base para añadir herramientas
(consultar inventario, agendar citas, etc.).

## Lo que hace la plantilla por ti

### Agrupación de mensajes
La gente escribe en ráfagas ("hola" / "una pregunta" / "¿tienen envíos?"). Los mensajes se acumulan y el
agente recibe **uno solo** con todo, `AGENT_DEBOUNCE_SECONDS` (4 s) después del último.

### Cola durable y orden
- Cola en Redis: si la app se reinicia a mitad de una respuesta, ese lote se reprocesa al arrancar.
- Un candado por chat: nunca se procesan dos lotes del mismo chat a la vez (respuestas en orden).
- Chats distintos se atienden en paralelo (hasta `AGENT_MAX_CONCURRENCY`).
- Si el agente falla, se reintenta con espera creciente (`AGENT_MAX_RETRIES`). Los errores de envío que
  no se arreglan reintentando (p. ej. número inexistente) no se reintentan. Los lotes descartados quedan
  en la lista Redis `wa:dead`.
- Diseñada para **una réplica** de la app.

### Memoria
Tabla `messages` en la base `agent` (se crea sola). Guarda mensajes del cliente (`user`), del bot
(`assistant`) y de los asesores (`human`), así el agente conoce lo que habló un humano antes.

```bash
docker compose exec postgres psql -U evolution -d agent \
  -c "select role, content, created_at from messages order by id desc limit 20"
```

### Filtros
- Grupos ignorados (`AGENT_REPLY_GROUPS=false`), estados y canales siempre ignorados.
- `AGENT_ALLOWED_NUMBERS` para limitar a quién responde.
- Duplicados de Evolution filtrados.

## Traspaso bot ⇄ humano

**El bot se calla en un chat cuando:**
1. El agente devuelve `handoff=True` (o Claude usa `transfer_to_human`).
2. **Un asesor responde** desde Chatwoot o desde el teléfono vinculado. Se detecta automáticamente: todo
   mensaje enviado desde tu número que no envió el bot cuenta como humano.
3. **El cliente lo satura** (muchos mensajes seguidos o temas ajenos): pausa de 5, 10, 15… minutos. Ver [web.md](web.md#clientes-que-saturan-al-bot).

**El bot vuelve a responder cuando:**
1. Se **resuelve** la conversación en Chatwoot (la app registra sola el webhook necesario al arrancar).
2. Se marca **resuelto** en `/panel/conversaciones`.
3. Pasan `HANDOFF_TTL_HOURS` (24 h), solo si no hay un caso abierto.
4. Lo liberas a mano por la API.
5. Nadie del equipo le responde al cliente en `HUMAN_REPLY_MINUTES` (10). El caso sigue abierto. Ver [web.md](web.md#si-el-equipo-no-responde).

Mientras un humano atiende, los mensajes del cliente se siguen guardando en el historial.

```bash
make handoffs                                        # chats en manos de un humano
KEY=$(grep ^APP_API_KEY= .env | cut -d= -f2)
curl -X DELETE -H "X-API-Key: $KEY" \
  "localhost:7400/handoff/main/573001234567@s.whatsapp.net"     # devolver el chat al bot
curl -X POST -H "X-API-Key: $KEY" \
  "localhost:7400/handoff/main/573001234567@s.whatsapp.net"     # silenciar el bot en ese chat
```

## Probar

```bash
make test        # pruebas automáticas (no requieren Docker ni claves)
```

Prueba real: `AGENT=echo`, `AGENT_ALLOWED_NUMBERS=<tu otro número>`, `make restart-app` y escribe desde ese
número. Escribe varios mensajes seguidos (llega una sola respuesta), luego *humano* (traspaso), luego
responde desde Chatwoot y resuelve la conversación (el bot vuelve). Sigue todo con `make logs`.
