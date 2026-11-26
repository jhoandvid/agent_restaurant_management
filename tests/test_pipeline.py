from agent_with_whatsapp import handlers, pipeline
from agent_with_whatsapp.agents import Reply, Turn
from conftest import wa_event

CHAT = "573001112233@s.whatsapp.net"


class StubAgent:
    def __init__(self, reply: Reply | None = None, fail: int = 0):
        self.turns: list[Turn] = []
        self._reply = reply or Reply(text="respuesta")
        self._fail = fail

    async def reply(self, turn: Turn) -> Reply | None:
        self.turns.append(turn)
        if self._fail:
            self._fail -= 1
            raise RuntimeError("fallo simulado")
        return self._reply


async def run_queue(ctx):
    for key, msgs in await ctx.buffer.claim_due():
        await pipeline.process_batch(key, msgs, ctx)


async def test_reply_and_history(ctx):
    ctx.agent = StubAgent()
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await handlers.dispatch(wa_event("¿precio?", "A2"), ctx)
    await run_queue(ctx)
    assert len(ctx.agent.turns) == 1 and ctx.agent.turns[0].text == "hola\n¿precio?"
    assert ctx.evolution.sent == [{"number": CHAT, "text": "respuesta", "instance": "main"}]
    hist = await ctx.store.history("main", CHAT, 10)
    assert [(h.role, h.content) for h in hist] == [("user", "hola"), ("user", "¿precio?"), ("assistant", "respuesta")]
    # el siguiente turno recibe el historial
    await handlers.dispatch(wa_event("gracias", "A3"), ctx)
    await run_queue(ctx)
    assert len(ctx.agent.turns[1].history) == 3


async def test_duplicate_webhook_ignored(ctx):
    ctx.agent = StubAgent()
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await run_queue(ctx)
    assert ctx.agent.turns[0].text == "hola"


async def test_agent_requests_handoff(ctx):
    ctx.agent = StubAgent(Reply(handoff=True, handoff_reason="pide humano"))
    await handlers.dispatch(wa_event("quiero un humano", "A1"), ctx)
    await run_queue(ctx)
    assert ctx.evolution.sent[0]["text"] == ctx.settings.handoff_message
    assert await ctx.handoff.is_active("main", CHAT)
    # mientras lo atiende un humano, el bot no responde pero guarda el historial
    await handlers.dispatch(wa_event("¿hola?", "A2"), ctx)
    await run_queue(ctx)
    assert len(ctx.agent.turns) == 1 and len(ctx.evolution.sent) == 1
    assert (await ctx.store.history("main", CHAT, 10))[-1].content == "¿hola?"


async def test_human_reply_silences_bot(ctx):
    ctx.agent = StubAgent()
    # un asesor responde desde Chatwoot / el teléfono
    await handlers.dispatch(wa_event("Hola, soy Laura", "H1", from_me=True, event="send.message"), ctx)
    assert await ctx.handoff.is_active("main", CHAT)
    await handlers.dispatch(wa_event("gracias Laura", "A1"), ctx)
    await run_queue(ctx)
    assert ctx.agent.turns == []
    assert [h.role for h in await ctx.store.history("main", CHAT, 10)] == ["human", "user"]


async def test_bot_own_message_does_not_trigger_handoff(ctx):
    ctx.agent = StubAgent()
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await run_queue(ctx)
    # Evolution notifica el envío del propio bot (mismo texto / id)
    await handlers.dispatch(wa_event("respuesta", "BOT1", from_me=True, event="send.message"), ctx)
    assert not await ctx.handoff.is_active("main", CHAT)


async def test_release_handoff_from_chatwoot(ctx):
    await ctx.handoff.activate("main", CHAT, "x")
    assert await ctx.handoff.release_chat(CHAT) == 1
    assert not await ctx.handoff.is_active("main", CHAT)


async def test_filters_groups_and_allowed_numbers(ctx):
    ctx.agent = StubAgent()
    await handlers.dispatch(wa_event("en grupo", "G1", group=True), ctx)
    ctx.settings.agent_allowed_numbers = "570000000000"
    await handlers.dispatch(wa_event("no permitido", "A1"), ctx)
    await run_queue(ctx)
    assert ctx.agent.turns == []


async def test_failure_retries_without_losing_messages(ctx):
    ctx.agent = StubAgent(fail=1)
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await run_queue(ctx)  # falla
    assert ctx.evolution.sent == []
    await ctx.redis.zadd("wa:due", {f"main|{CHAT}": 0})
    await run_queue(ctx)  # reintento
    assert ctx.evolution.sent[0]["text"] == "respuesta"


async def test_generic_agent_replies_once_per_cooldown(ctx):
    from agent_with_whatsapp.agents.generic import GenericAgent

    ctx.agent = GenericAgent(ctx.settings)
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    await run_queue(ctx)
    assert [m["text"] for m in ctx.evolution.sent] == [ctx.settings.agent_generic_message]
    # dentro del cooldown no vuelve a responder
    await handlers.dispatch(wa_event("¿sigues ahí?", "A2"), ctx)
    await run_queue(ctx)
    assert len(ctx.evolution.sent) == 1


async def test_generic_message_when_agent_keeps_failing(ctx):
    ctx.agent = StubAgent(fail=99)
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    for _ in range(ctx.buffer.max_retries + 1):
        await ctx.redis.zadd("wa:due", {f"main|{CHAT}": 0})
        await run_queue(ctx)
    assert [m["text"] for m in ctx.evolution.sent] == [ctx.settings.agent_generic_message]
