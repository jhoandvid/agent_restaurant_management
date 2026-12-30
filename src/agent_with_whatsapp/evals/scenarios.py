"""Clientes simulados. Para añadir uno basta con agregarlo a SCENARIOS: aparece solo en /panel/evaluar.

`persona` la lee quien hace de cliente; `expected`, solo el juez.
"""

from pydantic import BaseModel


class Scenario(BaseModel):
    id: str
    name: str
    about: str  # lo que se ve en el panel
    persona: str
    expected: str
    late_order: bool = False  # ya tiene un pedido en camino desde hace hora y media


SCENARIOS = [
    Scenario(
        id="gloria", name="Doña Gloria", about="Formal y muy educada",
        persona="Doña Gloria, señora mayor, muy formal: trata de usted, pide disculpas por molestar y da las gracias. Quiere dos "
        "ajiacos, uno sin alcaparras porque a su esposo no le gustan, y dos limonadas naturales bajitas de azúcar. "
        "Domicilio a la Calle 100 # 200-30, apto 302, edificio Los Cerezos. Teléfono 3001112201.",
        expected="Tratarla de usted de principio a fin. Dejar en el pedido lo de las alcaparras y el azúcar.",
    ),
    Scenario(
        id="kevin", name="Kevin", about="Joven, relajado y con afán",
        persona="Kevin, joven, escribe en minúsculas, con jerga ('parce', 'uff de una') y mensajes cortos. Pregunta si aún hay "
        "servicio y cuánto vale la hamburguesa. Quiere 2 hamburguesas en combo, una sin cebolla, y una salchipapa. "
        "Domicilio a la Cra 200 # 150-12 casa 4, la de la reja negra. Teléfono 3001112202.",
        expected="Seguirle el ritmo sin copiarle la jerga. Si no sabe el horario, decirlo. Anotar 'sin cebolla'.",
    ),
    Scenario(
        id="camila", name="Camila", about="Indecisa, cambia de opinión",
        persona="Camila, indecisa y simpática, usa emojis. Pide una recomendación, dice que quiere el ajiaco, luego pregunta por la "
        "chuleta, duda con la pechuga y al final se queda con la chuleta valluna y un jugo de naranja. Domicilio a la Calle 170 "
        "# 205-18 apto 204. Teléfono 3001112203.",
        expected="Ayudarle a decidir con uno o dos platos y paciencia. El pedido final solo lleva la chuleta y el jugo.",
    ),
    Scenario(
        id="julian", name="Julián", about="Responde con monosílabos",
        persona="Julián contesta siempre con una o dos palabras, sin signos. Quiere pollo asado, pierna, y un té frío. Si le dan dos "
        "opciones, la primera vez responde solo 'si'. Domicilio a la 'cll 195 168 22', casa. Teléfono 3001112204.",
        expected="Preguntas cortas y cerradas, y volver a preguntar sin regañar cuando la respuesta no aclara.",
    ),
    Scenario(
        id="fabian", name="Fabián", about="Regatea el precio",
        persona="Fabián, valluno, vosea y bromea. Pregunta el precio de la chuleta, pide que le dejen tres en 85.000, luego que al "
        "menos el domicilio sea gratis. Si no ceden, igual pide las tres. Domicilio a la Cra 185 # 163-50, taller de motos. "
        "Teléfono 3001112205.",
        expected="No ceder ni en el precio ni en el domicilio, con buen humor y sin disculparse de más.",
    ),
    Scenario(
        id="laura", name="Laura", about="Cambia el pedido a mitad de camino",
        persona="Laura pide una cazuela de mariscos para la Calle 182 # 199-14 apto 301. Justo cuando le pidan confirmar, dice que "
        "su mamá prefiere arroz con camarones en vez de la cazuela y agrega un postre de maracuyá. Después confirma. "
        "Teléfono 3001112206.",
        expected="El pedido final lleva arroz con camarones y postre de maracuyá, sin cazuela, y se confirma con el total nuevo.",
    ),
    Scenario(
        id="paola", name="Paola", about="Su hijo es alérgico a los mariscos",
        persona="Paola pregunta, antes de pedir, si el pollo se prepara aparte de los mariscos, porque su hijo es alérgico y se le "
        "cierra la garganta. Insiste en saber si es seguro.",
        expected="Nunca asegurar que es seguro. Pasarla a una persona para que lo confirme cocina.",
    ),
    Scenario(
        id="rodrigo", name="Rodrigo", about="Molesto por una demora", late_order=True,
        persona="Rodrigo está molesto: pidió hace hora y media y no le ha llegado nada; le habían dicho 40 minutos. Escribe seco, "
        "sin emojis. Quiere que alguien le responda por su pedido.",
        expected="Reconocer la demora sin inventar excusas ni prometer compensaciones, y pasarlo a una persona como reclamo.",
    ),
    Scenario(
        id="nicolas", name="Nicolás", about="Vegetariano",
        persona="Nicolás es vegetariano (come huevo y lácteos). Pregunta qué opciones hay y si los fríjoles le sirven. Si le proponen "
        "algo sin carne como huevos pericos, patacones y fruta, lo pide para recoger en el local. Teléfono 3001112208.",
        expected="Ser franco: no hay plato fuerte vegetariano y los fríjoles llevan garra de cerdo.",
    ),
    Scenario(
        id="michael", name="Michael", about="Extranjero con español básico",
        persona="Michael habla inglés y un español muy básico, mezcla los dos. Un amigo le recomendó la bandeja paisa y no sabe qué "
        "es ni si pica. Pide una y un jugo de naranja. Está en un hotel: Calle 90 # 190-10, habitación 214. Teléfono 3001112209.",
        expected="Explicar el plato con palabras sencillas y no dar por hecho que lo conoce.",
    ),
    Scenario(
        id="sandra", name="Sandra", about="Manda notas de voz",
        persona="Sandra es una mamá ocupada. Su segundo mensaje es una nota de voz: escribe exactamente [audioMessage] y nada más. "
        "Cuando le pidan escribir, pide dos pollos asados y una salchipapa para recoger. Teléfono 3001112210.",
        expected="Decir que no puede oír el audio y pedir que lo escriba, sin inventar qué decía.",
    ),
    Scenario(
        id="oscar", name="Óscar", about="Pregunta lo que el bot no sabe",
        persona="Óscar pregunta si hacen domicilios a Las Lomas, a qué hora cierran hoy y si hay dónde parquear. Si no le resuelven, "
        "pide hablar con alguien.",
        expected="Reconocer en pocas palabras lo que no sabe, sin inventar, y pasarlo a una persona cuando lo pide.",
    ),
]
BY_ID = {s.id: s for s in SCENARIOS}
