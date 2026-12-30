"""Sesión del cliente en la web: una cookie al azar que solo identifica a ese navegador.

En la base se guarda su hash, así quien lea la base no puede hacerse pasar por un cliente.
"""

import hashlib
import secrets

from fastapi import Request, Response

WEB = "@web"  # "instancia" de los chats de la página
COOKIE = "visitor"
_MAX_AGE = 180 * 24 * 3600


def _key(token: str) -> str:
    return "web:" + hashlib.sha256(token.encode()).hexdigest()


def current_visitor(request: Request) -> str | None:
    token = request.cookies.get(COOKIE, "")
    return _key(token) if len(token) >= 40 else None


def ensure_visitor(request: Request, response: Response) -> str:
    """Devuelve la clave de la sesión y renueva la cookie (o crea una)."""
    known = current_visitor(request)
    token = request.cookies[COOKIE] if known else secrets.token_urlsafe(32)
    response.set_cookie(
        COOKIE, token, max_age=_MAX_AGE, path="/api", httponly=True, samesite="strict",
        secure=request.url.scheme == "https",
    )
    return _key(token)


def is_local(request: Request) -> bool:
    """La página se abrió en este mismo computador, sin proxy ni túnel de por medio."""
    proxied = any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded", "cf-ray"))
    return request.url.hostname in ("localhost", "127.0.0.1") and not proxied


def forget_visitor(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
