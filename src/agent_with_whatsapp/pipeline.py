"""Flujo del agente: mensaje entrante -> cola (agrupa) -> agente -> respuesta -> historial.

    WhatsApp ─▶ webhook ─▶ on_incoming ─▶ MessageBuffer (Redis) ─▶ worker ─▶ process_batch
                                                                             │
                                  ┌──────────── handoff activo? ── sí ──▶ solo guarda historial
                                  └─ no ─▶ Agent.reply(Turn) ─▶ send_text ─▶ historial
                                                     └─ handoff=True ─▶ silencio + Chatwoot
"""

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from . import payments
from .agents.base import Reply, Turn, render_message
from .conversation.cases import bot_history, count_message, is_attended, open_case
from .evolution.client import EvolutionError
from .evolution.schemas import IncomingMessage
from .shop import CustomerData, OrderDesk, OrderFilter
from .shop.menu_pdf import menu_pdf_base64
from .resume import apology

if TYPE_CHECKING:
    from .config import Settings
    from .handlers import Context

log = logging.getLogger(__name__)


def _ignored_chat(jid: str) -> bool:
    return jid.endswith("@broadcast") or jid.startswith("status@") or jid.endswith("@newsletter")


def is_customer_chat(msg: IncomingMessage, s: "Settings") -> bool:
    """Chat con una persona y, si hay AGENT_ALLOWED_NUMBERS, de las permitidas."""
    return not (
        _ignored_chat(msg.remote_jid) or msg.is_group or (s.allowed_numbers and msg.number not in s.allowed_numbers)
    )


async def on_incoming(msg: IncomingMessage, ctx: "Context") -> None:
    """Mensaje de un cliente."""
    s = ctx.settings
    if _ignored_chat(msg.remote_jid):
        return
    if msg.is_group and not s.agent_reply_groups:
        return
    if s.allowed_numbers and msg.number not in s.allowed_numbers:
        return
    await _save_contact(msg, ctx)
    if ctx.agent is not None and not msg.is_group:  # en un grupo escriben muchos: no es saturar
        await count_message(ctx, msg.instance, msg.remote_jid)
    if ctx.agent is None or await is_attended(ctx, msg.instance, msg.remote_jid):
        # Lo atiende un humano o está en pausa: solo guardamos el historial
        await ctx.store.add(msg.instance, msg.remote_jid, "user", render_message(msg), msg.message_id)
        return
    await ctx.buffer.push(msg)


async def _save_contact(msg: IncomingMessage, ctx: "Context") -> None:
    """Con qué nombre aparece en la bandeja del panel."""
    try:
        customer = await ctx.shop.customer(msg.phone) if msg.phone else None
        name = (customer.name if customer else "") or msg.push_name or ""
        await ctx.store.set_contact(msg.instance, msg.remote_jid, msg.phone or "", name)
    except Exception:  # no dejar al cliente sin respuesta por esto
        log.exception("No se pudo guardar el contacto de %s", msg.remote_jid)


async def on_outgoing(msg: IncomingMessage, ctx: "Context") -> None:
    """Mensaje enviado desde tu número: si no lo envió el bot, lo envió un humano."""
    if _ignored_chat(msg.remote_jid) or msg.is_group:
        return
    if await ctx.handoff.is_bot_message(msg.instance, msg.remote_jid, msg.message_id, msg.text):
        return
    text = render_message(msg)
    await ctx.store.add(msg.instance, msg.remote_jid, "human", text, msg.message_id)
    if ctx.agent is not None:
        await ctx.handoff.activate(msg.instance, msg.remote_jid, "Respondió un humano")
        log.info("[%s] %s: humano respondió, bot en silencio", msg.instance, msg.number)


async def process_batch(key: str, msgs: list[IncomingMessage], ctx: "Context") -> None:
    instance, chat_id = ctx.buffer.split_key(key)
    try:
        if await is_attended(ctx, instance, chat_id):
            await _store_user(msgs, ctx)
            await ctx.buffer.done(key)
            return

        last = msgs[-1]
        history = await bot_history(ctx, instance, chat_id)
        resumed = [m for m in msgs if m.stored]
        for _ in resumed:  # lo pendiente ya está guardado: va como mensaje nuevo, no como historial
            if history and history[-1].role == "user":
                history.pop()
        turn = Turn(
            instance=instance, chat_id=chat_id, number=last.number,
            contact_name=last.push_name, messages=msgs, history=history,
        )
        # Sin teléfono (LID) la conversación se recuerda igual, pero como no verificada
        turn.desk = await OrderDesk.open(ctx.shop, f"wa:{last.phone or chat_id}", last.phone)
        turn.desk.chat = (instance, chat_id)
        if last.phone:
            turn.customer = await ctx.shop.customer(last.phone)
            turn.orders = (await ctx.shop.orders(OrderFilter(phone=last.phone, limit=3))).items
        if last.message_id:
            _background(ctx.evolution.mark_as_read(chat_id, last.message_id, instance=instance))
        _background(ctx.evolution.send_presence(chat_id, "composing", delay=3000, instance=instance))

        assert ctx.agent is not None
        reply = await payments.from_whatsapp(ctx, turn) or await ctx.agent.reply(turn)
        if reply and reply.customer and last.phone:
            await _save_customer(last.phone, reply.customer, ctx)
        if resumed and reply and reply.text:
            reply.text = f"{apology(await ctx.store.case(instance, chat_id) is not None)}\n\n{reply.text}"
        sent_id, sent_text = await _deliver(reply, turn, ctx)
    except EvolutionError as exc:
        # 4xx (p. ej. número inexistente) no se arregla reintentando; 429/5xx sí
        retryable = exc.status_code == 429 or exc.status_code >= 500
        log.error("Evolution rechazó el envío a %s (%s): %s", key, exc.status_code, exc.body)
        await ctx.buffer.fail(key, retryable=retryable)
        return
    except Exception:
        log.exception("Error procesando %s (se reintentará)", key)
        if await ctx.buffer.fail(key):
            await _send_generic_fallback(instance, chat_id, ctx)
        return

    # Ya se respondió: a partir de aquí los errores no deben provocar un reenvío
    try:
        await _store_user(msgs, ctx)
        if sent_text:
            await ctx.store.add(instance, chat_id, "assistant", sent_text, sent_id)
        if turn.desk.off_topic and not last.is_group:
            await ctx.spam.off_topic(instance, chat_id)
    except Exception:
        log.exception("No se pudo guardar el historial de %s", key)
    await ctx.buffer.done(key)


async def _save_customer(phone: str, data: CustomerData, ctx: "Context") -> None:
    try:
        await ctx.shop.update_customer(phone, {k: v for k, v in data.model_dump().items() if v})
    except Exception:  # no dejar al cliente sin respuesta por esto
        log.exception("No se pudo guardar la ficha de %s", phone)


async def _deliver(reply: Reply | None, turn: Turn, ctx: "Context") -> tuple[str | None, str | None]:
    if reply is None:
        return None, None
    text = reply.text or (ctx.settings.handoff_message if reply.handoff else None)
    pdf = None
    if text and turn.desk:
        if turn.desk.send_menu:
            pdf = await asyncio.to_thread(menu_pdf_base64)
            if pdf:
                turn.desk.products = []  # ya van en el PDF
            else:
                log.warning("No está carta.pdf: la carta se envía escrita")
        text = await turn.desk.with_payment(text + _as_text(turn.desk), web=False)
    sent_id = None
    if text:
        await ctx.handoff.expect_bot_message(turn.instance, turn.chat_id, text)
        if pdf:  # un solo mensaje, con el texto como pie: si falla, el reintento no repite nada
            res = await ctx.evolution.send_media(
                turn.chat_id, pdf, "document", mimetype="application/pdf", caption=text, file_name="Carta.pdf",
                instance=turn.instance,
            )
        else:
            res = await ctx.evolution.send_text(turn.chat_id, text, instance=turn.instance, delay=800)
        sent_id = (res or {}).get("key", {}).get("id") if isinstance(res, dict) else None
        if sent_id:
            await ctx.handoff.mark_bot_message(turn.instance, sent_id)
    if reply.handoff:
        reason = reply.handoff_reason or "Solicitado por el agente"
        await open_case(ctx, turn.instance, turn.chat_id, reply.case_kind, reason, reply.order_number)
        log.info("[%s] %s: traspaso a humano (%s)", turn.instance, turn.number, reason)
        if ctx.chatwoot:
            try:
                await ctx.chatwoot.escalate(turn.number, reason, ctx.settings.chatwoot_handoff_label)
            except Exception:
                log.exception("No se pudo marcar el traspaso en Chatwoot")
    return sent_id, text


def _as_text(desk: OrderDesk) -> str:
    """WhatsApp no tiene las tarjetas ni los botones de la web: van escritos."""
    parts = [f"• {p.name}: ${p.price:,}".replace(",", ".") for p in desk.products]
    text = "\n\n" + "\n".join(parts) if parts else ""
    return text + ("\n\nPuedes responder: " + " / ".join(desk.options) if desk.options else "")


async def _send_generic_fallback(instance: str, chat_id: str, ctx: "Context") -> None:
    """El agente falló en todos los intentos: que el cliente no se quede sin respuesta."""
    text = ctx.settings.agent_generic_message
    try:
        await ctx.handoff.expect_bot_message(instance, chat_id, text)
        res = await ctx.evolution.send_text(chat_id, text, instance=instance)
        if isinstance(res, dict) and (msg_id := res.get("key", {}).get("id")):
            await ctx.handoff.mark_bot_message(instance, msg_id)
        await ctx.store.add(instance, chat_id, "assistant", text, None)
    except Exception:
        log.exception("Tampoco se pudo enviar el mensaje genérico a %s", chat_id)


async def _store_user(msgs: list[IncomingMessage], ctx: "Context") -> None:
    for m in msgs:
        if not m.stored:
            await ctx.store.add(m.instance, m.remote_jid, "user", render_message(m), m.message_id)


_tasks: set[asyncio.Task] = set()


def _background(coro) -> None:  # noqa: ANN001
    async def run() -> None:
        with contextlib.suppress(Exception):
            await coro

    t = asyncio.create_task(run())
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def worker(ctx: "Context", stop: asyncio.Event) -> None:
    """Saca de la cola los chats listos y los procesa (en paralelo entre chats, en orden dentro de cada chat)."""
    if n := await ctx.buffer.recover():
        log.warning("Recuperados %s lotes pendientes de una ejecución anterior", n)
    sem = asyncio.Semaphore(ctx.settings.agent_max_concurrency)
    running: set[asyncio.Task] = set()

    async def run(key: str, msgs: list[IncomingMessage]) -> None:
        async with sem:
            await process_batch(key, msgs, ctx)

    log.info("Worker del agente iniciado (debounce %.1fs)", ctx.settings.agent_debounce_seconds)
    while not stop.is_set():
        try:
            for key, msgs in await ctx.buffer.claim_due():
                t = asyncio.create_task(run(key, msgs))
                running.add(t)
                t.add_done_callback(running.discard)
        except Exception:
            log.exception("Error leyendo la cola")
            await asyncio.sleep(2)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=0.5)
    # Lo que quede a medias se recupera en el próximo arranque
    for t in running:
        t.cancel()
