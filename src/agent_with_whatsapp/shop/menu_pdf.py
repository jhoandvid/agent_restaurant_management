"""La carta en PDF: se envía por WhatsApp y se enlaza en el chat web. Se cambia en frontend/public/static/carta.pdf."""

import base64
from pathlib import Path

MENU_PDF = Path(__file__).parent.parent / "web" / "dist" / "static" / "carta.pdf"
MENU_PDF_URL = "/static/carta.pdf"


def menu_pdf_base64() -> str | None:
    return base64.b64encode(MENU_PDF.read_bytes()).decode() if MENU_PDF.is_file() else None
