# Telegram

El bot atiende en Telegram igual que en WhatsApp: pedidos, carta en PDF, comprobantes de pago, traspaso a una persona y
respuestas del equipo desde `/panel/conversaciones`. La app pregunta por mensajes nuevos, así que no hace falta un dominio
ni abrir puertos.

## Conectar

1. En Telegram, escríbele a **@BotFather**, envía `/newbot` y elige el nombre y el usuario (debe terminar en `bot`).
2. Copia el token en `.env`: `TELEGRAM_BOT_TOKEN=123456:ABC…`. Es una clave: quien la tenga controla el bot.
3. `make restart-app`. En `/panel/configuracion` aparece el enlace `t.me/…` cuando queda conectado.

El mismo token no puede estar en dos apps a la vez.

## Qué agente responde

El de `AGENT`, el mismo de WhatsApp.

| `AGENT` | Quién puede hablar con él |
|---|---|
| `guided` | Todos. Sin IA: solo entiende frases sencillas |
| `claude` | Todos. Necesita `ANTHROPIC_API_KEY` |
| `personal` | Solo tú, con tu suscripción: pon únicamente tu id en `TELEGRAM_ALLOWED_IDS` |

Tu id sale en los logs (`make logs`) al escribirle al bot: `[@telegram] Ana (123456789): hola`.

## Diferencias con WhatsApp

- Telegram no da el teléfono: el bot lo pide para el pedido. También sirve compartir el contacto propio.
- Las respuestas rápidas salen como botones, y hay comandos: `/carta`, `/pedidos` y `/asesor`.
- El equipo contesta desde el panel (no hay teléfono donde abrir el chat). Ahí también se ven las fotos y se oyen los audios
  de los últimos 200 mensajes, de hasta 20 MB.
- Solo chats privados: en grupos no responde. No pasa por Chatwoot.
