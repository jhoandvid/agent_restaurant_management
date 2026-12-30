"""Interfaz de agentes.

Para conectar tu propio agente implementa `Agent.reply` y define en .env:

    AGENT=mi_paquete.mi_modulo:MiAgente

La clase se construye con `MiAgente(settings)`.
"""

import importlib
from typing import TYPE_CHECKING

from .base import Agent, HistoryItem, Reply, Turn

if TYPE_CHECKING:
    from ..config import Settings

__all__ = ["Agent", "HistoryItem", "Reply", "Turn", "load_agent"]

_BUILTIN = {
    "generic": "agent_with_whatsapp.agents.generic:GenericAgent",
    "guided": "agent_with_whatsapp.agents.guided:GuidedAgent",
    "personal": "agent_with_whatsapp.agents.personal:PersonalAgent",
    "echo": "agent_with_whatsapp.agents.echo:EchoAgent",
    "claude": "agent_with_whatsapp.agents.claude:ClaudeAgent",
}


def load_agent(settings: "Settings", spec: str | None = None) -> Agent | None:
    spec = (settings.agent if spec is None else spec).strip()
    if not spec or spec.lower() == "none":
        return None
    path = _BUILTIN.get(spec.lower(), spec)
    module_name, _, cls_name = path.partition(":")
    if not cls_name:
        raise ValueError(f"AGENT inválido '{spec}'. Usa generic|none|echo|guided|personal|claude|paquete.modulo:Clase")
    cls = getattr(importlib.import_module(module_name), cls_name)
    return cls(settings)
