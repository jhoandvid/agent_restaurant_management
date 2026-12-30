"""Saca nombre y dirección de un mensaje de WhatsApp con reglas simples (sin IA ni costo).

Prefiere no guardar nada antes que guardar algo equivocado: solo reconoce frases explícitas.
"""

import re

from .models import CustomerData

_WORD = r"[^\W\d_]+(?:['’-][^\W\d_]+)*"
_NAME = re.compile(rf"\b(?:me llamo|mi nombre es|(?:mi )?nombre(?: completo)?\s*:|a nombre de)\s*({_WORD}(?: +{_WORD}){{0,5}})", re.I)
# "soy" es ambiguo ("soy alérgica"): solo vale si sigue una palabra con mayúscula inicial
_NAME_SOY = re.compile(r"\b[Ss]oy ((?:[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+)(?: [A-ZÁÉÍÓÚÑ][a-záéíóúñü]+){0,3})\b")
_PARTICLES = {"de", "del", "la", "las", "los"}
_NOT_NAME = {
    "y", "e", "o", "a", "en", "con", "para", "por", "que", "mi", "mis", "es", "un", "una", "el", "se", "me", "te",
    "vivo", "quiero", "quisiera", "necesito", "deseo", "estoy", "tengo", "soy", "pero", "gracias", "favor",
    "direccion", "dirección", "telefono", "teléfono", "celular", "cel", "tel", "cliente", "pedido", "atencion", "atención",
    "hola", "buenas", "buenos", "mucho", "gusto", "hoy", "desde", "cuando", "como", "mientras",
}  # fmt: skip

_VIA = r"(?:calle|cll?e?|carrera|cra|kra|cr|kr|avenida|av|diagonal|diag|dg|transversal|transv|tv)"
_SIDE = r"(?:\s*(?:bis|sur|norte|este|oeste)\b)*"
_ADDRESS = re.compile(
    rf"\b{_VIA}\b\.?\s*\d+\s?[a-z]?\b{_SIDE}\s*(?:#|n[o°º]\.?|n[uú]mero|con)?\s*\d+\s?[a-z]?\b{_SIDE}\s*[-–\s]\s*\d+\b"
    r"|\b(?:manzana|mz)\b\.?\s*\w{1,3}\s*,?\s*(?:casa|cs|lote|lt)\b\.?\s*\d+",
    re.I,
)
# Con etiqueta se acepta cualquier formato que lleve algún número ("Dirección: Km 5 vía La Calera")
_LABELED = re.compile(r"\b(?:mi direcci[oó]n(?: de entrega)? es|direcci[oó]n(?: de entrega)?\s*:)\s*([^\n]+)", re.I)
# Dónde termina la dirección y sigue otra cosa
_END = re.compile(
    r"\n|;|[.,]?\s+(?:y\s+)?(?:quiero|quisiera|necesito|deseo|gracias|por favor|porfa\w*|para|me|mi|a nombre|nombre|tel\w*|cel\w*"
    r"|pago|cu[aá]nto|soy)\b",
    re.I,
)


def extract_customer(text: str | None) -> CustomerData:
    if not text:
        return CustomerData()
    # Lo que se pregunta no es un dato del cliente ("¿están en la calle 10 # 5-20?")
    text = re.sub(r"¿[^?]*\?|[^\n.,;!?]*\?", "\n", text)
    return CustomerData(name=_name(text), address=_address(text))


def _name(text: str) -> str:
    for match in [*_NAME.finditer(text), *_NAME_SOY.finditer(text)]:
        words: list[str] = []
        for word in match[1].split():
            if word.lower() in _NOT_NAME:
                break
            words.append(word)
        while words and words[-1].lower() in _PARTICLES:
            words.pop()
        if words and words[0].lower() not in _PARTICLES:
            name = " ".join(words)
            if name.islower() or name.isupper():
                name = " ".join(w.lower() if w.lower() in _PARTICLES else w.capitalize() for w in words)
            return name[:80]
    return ""


def _address(text: str) -> str:
    if labeled := _LABELED.search(text):
        address = _until_end(labeled[1])
        if re.search(r"\d", address):
            return address
    if match := _ADDRESS.search(text):
        # Incluye lo que sigue: apartamento, barrio, referencias…
        return _until_end(text[match.start():], match.end() - match.start())
    return ""


def _until_end(text: str, start: int = 0) -> str:
    end = _END.search(text, start)
    return " ".join(text[: end.start() if end else None].split()).strip(" .,;")[:200]
