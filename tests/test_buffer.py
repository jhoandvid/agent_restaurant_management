import time

from agent_with_whatsapp.conversation import MessageBuffer
from agent_with_whatsapp.evolution import IncomingMessage
from conftest import wa_event


def msg(text, mid):
    return IncomingMessage.from_event(wa_event(text, mid))


async def test_groups_consecutive_messages(redis):
    buf = MessageBuffer(redis, debounce_seconds=0)
    for i, t in enumerate(["hola", "una pregunta", "¿tienen envíos?"]):
        await buf.push(msg(t, f"M{i}"))
    batches = await buf.claim_due()
    assert len(batches) == 1
    assert [m.text for m in batches[0][1]] == ["hola", "una pregunta", "¿tienen envíos?"]


async def test_waits_for_debounce(redis):
    buf = MessageBuffer(redis, debounce_seconds=60)
    await buf.push(msg("hola", "M1"))
    assert await buf.claim_due() == []


async def test_new_message_postpones(redis):
    buf = MessageBuffer(redis, debounce_seconds=0)
    await buf.push(msg("uno", "M1"))
    buf.debounce = 60
    await buf.push(msg("dos", "M2"))  # llega antes de procesar: aplaza el lote
    assert await buf.claim_due() == []


async def test_lock_prevents_parallel_processing(redis):
    buf = MessageBuffer(redis, debounce_seconds=0)
    await buf.push(msg("uno", "M1"))
    [(key, _)] = await buf.claim_due()
    await buf.push(msg("dos", "M2"))  # llega mientras se procesa el primero
    assert await buf.claim_due() == []  # mismo chat bloqueado
    await buf.done(key)
    [(_, second)] = await buf.claim_due()
    assert [m.text for m in second] == ["dos"]


async def test_fail_requeues_in_order_then_dead_letter(redis):
    buf = MessageBuffer(redis, debounce_seconds=0, max_retries=1)
    await buf.push(msg("uno", "M1"))
    [(key, _)] = await buf.claim_due()
    await buf.push(msg("dos", "M2"))
    await buf.fail(key)
    await redis.zadd("wa:due", {key: time.time() - 1})  # saltar la espera del reintento
    [(key, items)] = await buf.claim_due()
    assert [m.text for m in items] == ["uno", "dos"]
    await buf.fail(key)  # supera max_retries
    assert await redis.llen("wa:dead") == 1
    assert not await redis.exists(f"wa:proc:{key}")


async def test_recover_after_crash(redis):
    buf = MessageBuffer(redis, debounce_seconds=0)
    await buf.push(msg("uno", "M1"))
    await buf.claim_due()  # la app "muere" aquí
    restarted = MessageBuffer(redis, debounce_seconds=0)
    assert await restarted.recover() == 1
    [(_, items)] = await restarted.claim_due()
    assert [m.text for m in items] == ["uno"]


async def test_non_retryable_goes_straight_to_dead_letter(redis):
    buf = MessageBuffer(redis, debounce_seconds=0, max_retries=5)
    await buf.push(msg("uno", "M1"))
    [(key, _)] = await buf.claim_due()
    await buf.fail(key, retryable=False)
    assert await redis.llen("wa:dead") == 1
