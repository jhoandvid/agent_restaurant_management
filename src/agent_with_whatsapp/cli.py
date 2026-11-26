"""CLI para gestionar la instancia de WhatsApp en Evolution.

    uv run evo create            # crea la instancia definida en EVOLUTION_INSTANCE
    uv run evo qr                # guarda qr.png para escanearlo con WhatsApp
    uv run evo state             # estado de la conexión
    uv run evo send 573001234567 "hola"
    uv run evo webhook http://app:8000/webhook/evolution?token=...
    uv run evo chatwoot          # conecta la instancia con Chatwoot (usa CHATWOOT_* del .env)
    uv run evo list | logout | delete
"""

import argparse
import asyncio
import base64
import json
from typing import Any

from .config import get_settings
from .evolution import EvolutionClient, EvolutionError


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


async def _run(args: argparse.Namespace) -> None:
    s = get_settings()
    async with EvolutionClient(s.evolution_base_url, s.evolution_api_key, s.evolution_instance) as evo:
        inst = args.instance
        match args.cmd:
            case "create":
                _print(await evo.create_instance(inst))
            case "list":
                _print(await evo.fetch_instances())
            case "state":
                _print(await evo.connection_state(inst))
            case "qr":
                data = await evo.connect(inst)
                b64 = data.get("base64")
                if not b64:
                    _print(data)
                    return
                with open(args.out, "wb") as f:
                    f.write(base64.b64decode(b64.split(",", 1)[-1]))
                print(f"QR guardado en {args.out}. Escanéalo en WhatsApp > Dispositivos vinculados.")
                if code := data.get("pairingCode"):
                    print(f"Código de vinculación: {code}")
            case "send":
                _print(await evo.send_text(args.number, args.text, instance=inst))
            case "webhook":
                _print(await evo.set_webhook(args.url, instance=inst))
            case "chatwoot":
                if not (s.chatwoot_account_id and s.chatwoot_api_token):
                    raise SystemExit("Define CHATWOOT_ACCOUNT_ID y CHATWOOT_API_TOKEN en .env (ver docs/chatwoot.md)")
                res = await evo.set_chatwoot(
                    s.chatwoot_url_internal, s.chatwoot_account_id, s.chatwoot_api_token,
                    inbox_name=s.chatwoot_inbox_name, instance=inst,
                )
                res.pop("token", None)  # no imprimir el token
                _print(res)
            case "logout":
                _print(await evo.logout(inst))
            case "delete":
                _print(await evo.delete_instance(inst))


def main() -> None:
    p = argparse.ArgumentParser(prog="evo", description="Gestión de Evolution API")
    p.add_argument("-i", "--instance", help="nombre de instancia (por defecto EVOLUTION_INSTANCE)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("create", "list", "state", "logout", "delete", "chatwoot"):
        sub.add_parser(name)
    qr = sub.add_parser("qr")
    qr.add_argument("--out", default="qr.png")
    send = sub.add_parser("send")
    send.add_argument("number")
    send.add_argument("text")
    wh = sub.add_parser("webhook")
    wh.add_argument("url")
    args = p.parse_args()
    try:
        asyncio.run(_run(args))
    except EvolutionError as exc:
        _print({"status": exc.status_code, "error": exc.body})
        raise SystemExit(1) from exc
