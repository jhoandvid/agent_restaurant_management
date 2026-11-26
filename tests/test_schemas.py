from agent_with_whatsapp.evolution import IncomingMessage, WebhookEvent
from conftest import wa_event


def test_text_message():
    msg = IncomingMessage.from_event(wa_event("hola", "A1"))
    assert msg and msg.text == "hola" and msg.number == "573001112233" and not msg.is_group


def test_extended_text_and_caption():
    for message, expected in [
        ({"extendedTextMessage": {"text": "link"}}, "link"),
        ({"imageMessage": {"caption": "foto"}}, "foto"),
    ]:
        ev = WebhookEvent.model_validate({"event": "messages.upsert", "instance": "main", "data": {
            "key": {"remoteJid": "1@s.whatsapp.net", "fromMe": False, "id": "X"}, "message": message}})
        msg = IncomingMessage.from_event(ev)
        assert msg and msg.text == expected


def test_lid_uses_real_number():
    ev = WebhookEvent.model_validate({"event": "messages.upsert", "instance": "main", "data": {
        "key": {"remoteJid": "999@lid", "remoteJidAlt": "573009998877@s.whatsapp.net", "fromMe": False, "id": "L"},
        "message": {"conversation": "x"}}})
    msg = IncomingMessage.from_event(ev)
    assert msg and msg.number == "573009998877" and msg.remote_jid == "999@lid"


def test_media_without_text():
    ev = WebhookEvent.model_validate({"event": "messages.upsert", "instance": "main", "data": {
        "key": {"remoteJid": "1@s.whatsapp.net", "fromMe": False, "id": "M"},
        "message": {"audioMessage": {}}, "messageType": "audioMessage"}})
    msg = IncomingMessage.from_event(ev)
    assert msg and msg.text is None and msg.has_media and msg.message_type == "audioMessage"


def test_event_name_normalized():
    assert WebhookEvent(event="MESSAGES_UPSERT", instance="x").normalized_event == "messages.upsert"
