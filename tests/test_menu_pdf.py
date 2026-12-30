"""La carta en PDF cuando el cliente pide el menú."""

import base64

import pytest

from agent_with_whatsapp import handlers, webchat
from agent_with_whatsapp.agents.generic import GenericAgent
from agent_with_whatsapp.agents.guided import GuidedAgent
from agent_with_whatsapp.agents.order_tools import run_tool
from agent_with_whatsapp.shop import MemoryShop, OrderDesk, menu_pdf
from conftest import wa_event
from test_chat import web  # noqa: F401
from test_pipeline import CHAT, run_queue


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    path = tmp_path / "carta.pdf"
    path.write_bytes(b"%PDF-demo")
    monkeypatch.setattr(menu_pdf, "MENU_PDF", path)
    monkeypatch.setattr(webchat, "MENU_PDF", path)
    return path


@pytest.mark.parametrize("agent", [GenericAgent, GuidedAgent])
async def test_whatsapp_sends_the_pdf_every_time_it_is_asked(ctx, pdf, agent):
    ctx.agent = agent(ctx.settings)
    for i, text in enumerate(("hola", "me envías el menú?", "¿Qué precios tienen?")):
        await handlers.dispatch(wa_event(text, f"A{i}"), ctx)
        await run_queue(ctx)
    hello, *menus = ctx.evolution.sent
    assert "file" not in hello and len(menus) == 2
    for m in menus:
        assert m["file"] == "Carta.pdf" and base64.b64decode(m["media"]) == b"%PDF-demo" and "•" not in m["text"]


async def test_own_pdf_does_not_silence_the_bot(ctx, pdf):
    ctx.agent = GenericAgent(ctx.settings)
    await handlers.dispatch(wa_event("la carta por favor", "A1"), ctx)
    await run_queue(ctx)
    # El aviso de Evolution puede llegar antes de conocer el id: se reconoce por el texto
    event = wa_event("", "OTRO", from_me=True, event="send.message")
    event.data["message"] = {"documentWithCaptionMessage": {"message": {
        "documentMessage": {"caption": ctx.evolution.sent[0]["text"]}}}}
    await handlers.dispatch(event, ctx)
    assert not await ctx.handoff.is_active("main", CHAT)


async def test_without_the_file_the_menu_is_written(ctx, pdf):
    pdf.unlink()
    ctx.agent = GenericAgent(ctx.settings)
    await handlers.dispatch(wa_event("menú", "A1"), ctx)
    await run_queue(ctx)
    assert "file" not in ctx.evolution.sent[0] and "Limonada: $7.000" in ctx.evolution.sent[0]["text"]


def test_web_chat_links_the_pdf(web, pdf):  # noqa: F811
    b = web()
    assert b.say("Ver carta")["menu_pdf"] == "/static/carta.pdf"
    assert b.say("una limonada")["menu_pdf"] is None


async def test_claude_tool():
    desk = await OrderDesk.open(MemoryShop(), "wa:1")
    assert (await run_tool(desk, "send_menu", {}))[1] is False and desk.send_menu
