from agent_with_whatsapp.agents import HistoryItem, Turn
from agent_with_whatsapp.agents.claude import TRANSFER_TOOL, build_messages
from agent_with_whatsapp.evolution import IncomingMessage
from conftest import wa_event


def turn(history):
    msg = IncomingMessage.from_event(wa_event("¿abren hoy?", "A1"))
    return Turn("main", msg.remote_jid, msg.number, "Ana", [msg], history)


def test_first_message_includes_contact_header():
    msgs = build_messages(turn([]))
    assert msgs == [{"role": "user", "content": "[Cliente: Ana | +573001112233]\n¿abren hoy?"}]


def test_history_starts_with_user_and_maps_human():
    msgs = build_messages(turn([
        HistoryItem("assistant", "mensaje suelto del bot"),  # se descarta: debe empezar por user
        HistoryItem("user", "hola"),
        HistoryItem("human", "Hola, soy Laura"),
    ]))
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"].startswith("[Respuesta de un asesor humano]")
    assert msgs[-1]["content"] == "¿abren hoy?"


def test_transfer_tool_is_strict():
    assert TRANSFER_TOOL["strict"] is True
    assert TRANSFER_TOOL["input_schema"]["additionalProperties"] is False
