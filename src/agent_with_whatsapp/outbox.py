"""Mensajes que la app envía por su cuenta, fuera de una respuesta del agente."""

import logging
from typing import TYPE_CHECKING

from .agents.base import WEB

if TYPE_CHECKING:
    from .handlers import Context

log = logging.getLogger(__name__)


async def send(ctx: "Context", instance: str, chat_id: str, text: str) -> bool:
    """Escribe como el bot en ese chat. False si WhatsApp no lo recibió."""
    msg_id = None
    try:
        if instance != WEB:
            await ctx.handoff.expect_bot_message(instance, chat_id, text)
            res = await ctx.evolution.send_text(chat_id, text, instance=instance, delay=800)
            msg_id = (res.get("key") or {}).get("id") if isinstance(res, dict) else None
            if msg_id:
                await ctx.handoff.mark_bot_message(instance, msg_id)
        await ctx.store.add(instance, chat_id, "assistant", text, msg_id)
    except Exception:
        log.exception("No se pudo escribir en el chat %s", chat_id)
        return False
    return True
