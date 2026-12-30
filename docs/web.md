# Web del restaurante

Hecha en React + TypeScript (Vite). El código está en `frontend/` y la API en `src/agent_with_whatsapp/shop/`.
La sirve la misma app (puerto 7400): Docker la compila solo, así que basta con `make restart-app`.

| Página | Para quién | Qué hace |
|---|---|---|
| `/` | Clientes | Carta con fotos, carrito, pedido y chat para pedir conversando |
| `/pedidos` | Clientes | Sus pedidos en curso y anteriores: los 20 últimos hechos en ese navegador |
| `/pedido/{id}` | Clientes | Seguimiento del pedido |
| `/panel` | Administración | Todos los pedidos: búsqueda, filtros, detalle, cambio de estado y ventas del día |
| `/panel/conversaciones` | Administración | Chats de WhatsApp y de la web, con los que requieren atención en rojo; responder y resolver |
| `/panel/clientes` | Administración | Clientes: nombre, teléfono, dirección e historial de pedidos |
| `/panel/productos` | Administración | Crear, editar, marcar agotado y eliminar productos con foto y receta |
| `/panel/evaluar` | Administración | Probar al bot con clientes simulados y ver qué opina un juez (ver [Evaluar al bot](#evaluar-al-bot)) |
| `/panel/configuracion` | Administración | Encender o apagar el bot |
| `/panel/inventario` | Administración | Oculto por ahora (ver [Inventario](#inventario)). Materia prima: existencias, compras, pérdidas, conteos y qué falta comprar |

`/panel` pide la clave `APP_API_KEY` del `.env`. Se guarda solo en esa pestaña del navegador.
El nombre que ven los clientes se cambia con `RESTAURANT_NAME`.

La primera vez se carga una carta de ejemplo (productos y precios inventados): cámbiala en `/panel`.
Los precios son enteros en pesos colombianos.

**Carta de la panadería.** `carta/carta.json` tiene 50 productos y sus fotos están en `frontend/public/static/menu/`.
Se carga con `make restart-app` (publica las fotos) y luego `make carta`, que crea los que falten y marca como agotados
los de ejemplo. No modifica los productos que ya existen: los cambios se hacen en `/panel/productos`.
El origen y la licencia de cada foto están en `carta/creditos-fotos.md`.

**Carta en PDF.** Si el cliente pide el menú, WhatsApp le envía `frontend/public/static/carta.pdf` y el chat web le muestra
el enlace. Es un archivo fijo: si cambias precios en el panel, reemplázalo y ejecuta `make restart-app`.

## Encender o apagar el bot

En `/panel/configuracion`. Vale para Telegram, WhatsApp y el chat web, y se conserva al reiniciar. Apagado, los mensajes entran igual
y quien espera respuesta sale en rojo en `/panel/conversaciones` hasta que alguien conteste o lo marque resuelto. Los
comprobantes que lleguen por WhatsApp tampoco se leen solos. Al encenderlo, el bot contesta cuando el cliente vuelva a
escribir. Si hay `AGENT_ALLOWED_NUMBERS`, solo entran los mensajes de esos números, también con el bot apagado.

## Evaluar al bot

En `/panel/evaluar`, el botón **Probar el bot** pone a clientes simulados a conversar con el agente real de Telegram (o WhatsApp, si Telegram no está configurado) o de la web.
Un juez califica de 1 a 5 si resolvió, si los datos son correctos, el tono, la agilidad y los límites. Aprueba con promedio
de 4 o más y nada por debajo de 3. Corre en una tienda en memoria con tu carta: no envía mensajes ni crea pedidos.

- El cliente y el juez son Claude: necesitan `ANTHROPIC_API_KEY`, o `CLAUDE_CODE_OAUTH_TOKEN` abriendo el panel en `localhost`.
- Los clientes están en `src/agent_with_whatsapp/evals/scenarios.py`.
- Se guardan en Redis las últimas 20 evaluaciones, durante 30 días.

## Desarrollo

```bash
make web-dev   # http://localhost:5173, recarga al guardar y usa la API de :7400
make web       # compila; solo hace falta si corres la app fuera de docker
```

## API

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/store` | Nombre del restaurante |
| GET | `/api/products` | Productos disponibles |
| POST | `/api/orders` | Crear un pedido |
| GET / POST / DELETE | `/api/chat` | Conversación de este navegador / enviar `{"text", "cart"}` / olvidar los datos |
| GET | `/api/orders` | Pedidos de este navegador (cookie de sesión), sin datos personales |
| GET | `/api/orders/{id}` | Estado de un pedido (sin datos personales) |
| GET / POST | `/api/admin/products` | Listar todos / crear |
| PATCH / DELETE | `/api/admin/products/{id}` | Editar (solo los campos enviados) / eliminar |
| PUT | `/api/admin/products/{id}/image` | Subir foto: el archivo como cuerpo (JPG, PNG o WebP, máx. 5 MB) |
| PATCH | `/api/orders/{id}` | El cliente edita su pedido `nuevo`: `{"items": [...]}` con todo lo que debe quedar |
| POST | `/api/orders/{id}/cancel` | El cliente cancela su pedido `nuevo` |
| POST | `/api/orders/{id}/help` | Pedir ayuda a un encargado: `{"kind": "cancelacion", "text": "…"}` (`cancelacion`, `cambio` o `reclamo`) |
| GET | `/api/admin/conversations` | Conversaciones, primero las que más esperan. Filtros: `state`, `q`, `limit`, `offset` |
| GET | `/api/admin/conversations/{instance}/{chat_id}` | Mensajes, caso y pedidos |
| POST | `/api/admin/conversations/{instance}/{chat_id}/messages` | Responder al cliente: `{"text": "…"}`. También `/take` (callar al bot) y `/resolve` |
| GET / PUT | `/api/admin/bot-settings` | Ver / cambiar el interruptor del bot: `{"enabled": false}` |
| GET | `/api/admin/telegram` | Si Telegram está conectado y con qué usuario |
| GET | `/api/admin/conversations/{instance}/{chat_id}/file?id=…` | Adjunto de un chat de Telegram |
| GET / POST | `/api/admin/evals` | Clientes, canales e historial / empezar: `{"channel": "whatsapp", "scenarios": ["kevin"]}`. También `/{id}` y `POST /stop` |
| GET | `/api/admin/orders` | Pedidos, del más reciente al más antiguo. Filtros: `status` (repetible), `q`, `phone` (exacto), `since`, `limit` (máx. 100), `offset` |
| GET | `/api/admin/summary?since=2026-01-01T00:00:00Z` | Pedidos activos y ventas desde una fecha (sin cancelados) |
| PATCH | `/api/admin/orders/{id}` | Cambiar estado: `{"status": "preparando"}` |
| GET | `/api/admin/customers` | Clientes, primero los de actividad más reciente. Filtros: `q`, `limit` (máx. 100), `offset` |
| PATCH | `/api/admin/customers/{phone}` | Corregir `name` o `address` |
| GET / POST | `/api/admin/ingredients` | Insumos y productos sin receta / crear insumo |
| PATCH / DELETE | `/api/admin/ingredients/{id}` | Editar (menos la unidad) / eliminar, también de las recetas |
| GET / POST | `/api/admin/ingredients/{id}/movements` | Historial / registrar: `{"kind": "compra", "quantity": 5000, "total_cost": 150000}` |
| GET / PUT | `/api/admin/products/{id}/recipe` | Ver / reemplazar la receta: `{"items": [{"ingredient_id": 1, "quantity": 150}]}` |

Las rutas `/api/admin` exigen el header `X-API-Key: $APP_API_KEY`.
Estados: `por_pagar` (solo con pago anticipado), `nuevo`, `preparando`, `listo`, `en_camino`, `entregado`, `cancelado`.

```bash
curl -X POST localhost:7400/api/orders -H 'Content-Type: application/json' -d '{
  "customer_name": "Ana", "phone": "573001112233",
  "delivery": "domicilio", "address": "Calle 1 # 2-3",
  "items": [{"product_id": 1, "quantity": 2}],
  "expected_total": 48000
}'
```

El total se calcula en el servidor con los precios de la carta. `expected_total` es obligatorio: es el total que vio el
cliente y solo sirve para comparar. Si no coincide (cambió un precio o alguien alteró la solicitud) no se crea el pedido y
responde `409` con el `total` correcto. Enviar `total` o `price` da `422`. Si algo ya no está disponible responde `409` con
los `product_ids` afectados.

## Chat de pedidos

El botón "Pedir por chat" abre un bot que toma el pedido completo: muestra la carta, llena el mismo carrito de la página,
pide los datos que falten, confirma, y luego sirve para ver, repetir o cancelar pedidos.

| `WEB_AGENT` | Quién responde |
|---|---|
| `auto` (por defecto) | Claude si hay `ANTHROPIC_API_KEY`; si no, el guiado |
| `guided` | Preguntas y botones, sin IA ni costo. Entiende frases como "2 hamburguesas y una limonada" |
| `claude` | Conversación libre. Si falla o se llega a `WEB_CHAT_DAILY_LIMIT`, sigue el guiado |
| `personal` | Claude con tu suscripción (`CLAUDE_CODE_OAUTH_TOKEN`, de `claude setup-token`). Solo para probar tú: fuera de `localhost` responde el guiado |
| `none` | Sin chat |

**Sesión.** Una cookie `HttpOnly` identifica al navegador durante 180 días. Con ella se recuerdan nombre, teléfono,
dirección, conversación y pedidos (tabla `chat_state`), así que en la próxima compra el bot pregunta "¿Te lo envío ahí?" y
el formulario del carrito ya viene lleno. El cliente puede borrar todo con el botón de la papelera.

**Privacidad.** La web no comprueba de quién es un teléfono: si alguien escribe el de otra persona, el bot no le muestra
la dirección ni los pedidos de ese número. En WhatsApp el número sí está verificado y se usa la ficha del cliente.

## Pago anticipado

Se configura en `/panel/pagos`: cuentas (medio, número y titular) e indicaciones. Mientras esté apagado o sin cuentas, los
pedidos entran directo como `nuevo`.

1. Al confirmar, el pedido queda `por_pagar` y el cliente recibe el valor y las cuentas. Ese texto lo escribe el código, no el bot.
2. El cliente envía el comprobante (foto, captura o PDF, máx. 5 MB) por WhatsApp, en la página de su pedido o en el chat web,
   donde aparece el botón **Enviar comprobante** mientras el pedido lo espere.
3. Con `ANTHROPIC_API_KEY`, Claude copia los datos de la imagen y el código compara valor, quien recibe, si está completada y
   si ya se usó en otro pedido. Si algo no cuadra, se le dice al cliente qué. Sin la clave, queda para revisarlo a mano.
   Con `CLAUDE_CODE_OAUTH_TOKEN` se lee con tu suscripción, solo para probar tú: en `localhost` o, por WhatsApp, si tu número
   es el único en `AGENT_ALLOWED_NUMBERS`.
4. Alguien del equipo abre el pedido y toca **Pago validado**: entra como `nuevo` y el cliente recibe el agradecimiento. Con
   **No coincide** se le envía el motivo.

- Una captura se puede falsificar: valida solo cuando veas el dinero en la cuenta. Nada se aprueba automáticamente.
- Un pedido `por_pagar` no cuenta como venta ni se puede preparar. El cliente lo puede editar o cancelar mientras no haya un
  comprobante en revisión; después lo decide un encargado.
- Si el bot está callado en ese chat (caso abierto, chat tomado o pausa), un comprobante de WhatsApp no se registra hasta que
  el bot retome la conversación. Puedes verlo en WhatsApp y validar desde el pedido, que también lo permite sin comprobante.

| Método | Ruta | Uso |
|---|---|---|
| GET / PUT | `/api/admin/payment-settings` | Ver / guardar cuentas |
| GET | `/api/admin/orders/{id}/receipts`, `/api/admin/receipts/{id}/file` | Comprobantes |
| POST | `/api/admin/orders/{id}/payment` | `{"approved": true, "total": 55000}` o `{"approved": false, "total": 55000, "reason": "…"}` |
| GET / POST | `/api/orders/{id}/payment`, `/api/orders/{id}/receipt` | Solo desde el navegador donde se hizo el pedido |

## Conversaciones y casos

El bot abre un **caso** cuando hace falta una persona, y deja de responder en ese chat hasta que se marque resuelto:

| Pide el cliente | Pedido `nuevo` | Ya entró a cocina |
|---|---|---|
| Cancelar | Lo cancela él o el bot | Caso para un encargado |
| Cambiar productos | Lo edita él en la web; por WhatsApp, caso (con `claude` lo hace el bot) | Caso para un encargado |
| Queja, reclamo o hablar con alguien | Caso | Caso |

- **Rojo**: nadie ha contestado al último mensaje del cliente. **Amarillo**: ya se le contestó. Vuelve a rojo si escribe otra vez.
- El color se calcula con los mensajes, así que responder desde Chatwoot o desde el teléfono también cuenta.
- Marcar resuelto en el panel o resolver en Chatwoot cierra el caso, y el bot vuelve a atender. Resolver en el panel no
  cierra la conversación en Chatwoot.
- Para aprobar un cambio en cocina: devuelve el pedido a "Nuevo" (repone el inventario) y el cliente lo edita.
- Al editar, lo que ya estaba pedido conserva su precio; lo agregado va al precio de hoy.
- El cliente solo puede cambiar pedidos hechos en su mismo navegador: con el enlace se ven, pero no se tocan.
- Las palabras que cuentan como reclamo están en `agents/guided.py` (`case_reply`).

### Si el equipo no responde

Si un chat está en manos del equipo y el cliente lleva 10 minutos sin respuesta (`HUMAN_REPLY_MINUTES`; `0` lo desactiva), el
bot se disculpa por la demora, contesta lo pendiente y sigue atendiendo.

- El caso **sigue abierto y en rojo**: el bot acompaña, pero lo resuelve una persona. En el panel dice "Lo retomó el bot".
- Si alguien del equipo escribe, desde donde sea, el bot vuelve a callar y el tiempo empieza de nuevo.
- Si lo último del cliente fue una despedida ("ok, gracias"), el bot queda disponible sin escribir nada.
- Si el cliente lleva más de 24 horas sin escribir, el bot no le escribe: queda para el equipo.
- No aplica durante una pausa por saturación. En la web, `personal` no retoma chats: lo hace el guiado.

### Clientes que saturan al bot

El cliente no queda bloqueado: el bot deja de leerlo y de responderle, y el chat aparece como **Saturando** en el panel para
que lo atienda el equipo. En WhatsApp no se le avisa; en la web ve que el chat está en pausa.

| Motivo | Límite | Variable |
|---|---|---|
| Muchos mensajes seguidos | Más de 12 en 60 s | `SPAM_MAX_MESSAGES`, `SPAM_WINDOW_SECONDS` |
| Insiste en temas ajenos al restaurante (solo `claude` y `personal`) | 3 en una hora | `SPAM_MAX_OFF_TOPIC` |

- La primera pausa dura 5 minutos (`SPAM_PAUSE_MINUTES`) y cada reincidencia suma 5 más: 10, 15… hasta 60. Si sigue
  enviando mensajes durante la pausa, pasa a la siguiente. El nivel se olvida tras 24 h sin pausas nuevas.
- Al terminar la pausa el bot vuelve solo, sin leer lo escrito hasta entonces. Si alguien del equipo responde o toca **Tomar
  chat**, queda en control manual. **Devolver al bot** quita la pausa y reinicia el nivel.
- No aplica a grupos ni a chats que ya atiende una persona.

## Clientes

La tabla `customers` se llena sola. Cada cliente se identifica por su teléfono, siempre con código de país
(a un celular colombiano de 10 dígitos se le añade el 57), y su historial son los pedidos hechos con ese número.

| Origen | Qué guarda |
|---|---|
| Mensaje de WhatsApp | Teléfono y nombre de perfil. Además, nombre y dirección si los escribe: "me llamo Ana", "Dirección: …", "Calle 10 # 5-20 apto 301" (reglas en `shop/extract.py`, sin IA) |
| `AGENT=claude` | También lo que se diga de otras formas, con la herramienta `save_customer` |
| Pedido en la web | Completa nombre y dirección si faltan. Nunca los reemplaza: la web no comprueba de quién es el teléfono |
| Panel | Correcciones a mano |

El dato más reciente que escribe el cliente por WhatsApp reemplaza al anterior. No se guardan grupos ni, si está
definido `AGENT_ALLOWED_NUMBERS`, los demás números. Funciona también con `AGENT=none` y mientras atiende un humano.

## Inventario

> Oculto en el panel por ahora, junto con las recetas. Para mostrarlo: `SHOW_INVENTORY = true` en
> `frontend/src/features.ts` y `make restart-app`. La API y los datos siguen activos.

Las existencias solo cambian con un movimiento, y todos quedan en el historial del insumo:

| Movimiento | Efecto |
|---|---|
| `compra` | Suma. Si se indica lo pagado, actualiza el costo por unidad (el de la última compra) |
| `merma` | Resta lo dañado, vencido o perdido |
| `conteo` | Reemplaza la cantidad por la que hay de verdad |
| `consumo` | Automático: descuenta las recetas cuando el pedido pasa a `preparando` (o a un estado posterior), una sola vez |
| `devolucion` | Automático: si el pedido vuelve a `nuevo`, devuelve lo descontado |

- Un pedido `nuevo` no descuenta: la web es pública y un pedido falso vaciaría el inventario.
- Cancelar un pedido que ya se empezó a preparar no devuelve los insumos, porque ya se gastaron.
- Quedarse sin un insumo no bloquea la venta ni oculta el producto: la cantidad queda en negativo hasta que se corrija.
- Un producto sin receta no descuenta nada; el panel avisa cuáles son.

La primera vez se cargan 32 insumos típicos con existencias y costos en 0, y recetas aproximadas para los productos de
ejemplo que sigan en la carta. Ajusta los mínimos y las cantidades a los de tu cocina.

## Antes de publicarla en internet

- Ponla detrás de HTTPS y añade en el proxy un límite de peticiones a `POST /api/orders`: es pública y
  cualquiera podría crear pedidos falsos.
- `APP_API_KEY` también permite enviar mensajes de WhatsApp (`/send/text`). No la compartas con quien
  solo deba gestionar pedidos; para eso haría falta un acceso por usuario.
