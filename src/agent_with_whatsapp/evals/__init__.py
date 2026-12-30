"""Evaluación del bot: un cliente simulado conversa con él y un juez califica cómo le fue."""

from .routes import create_evals_router
from .runner import Evaluations

__all__ = ["Evaluations", "create_evals_router"]
