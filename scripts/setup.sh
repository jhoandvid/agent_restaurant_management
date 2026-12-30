#!/usr/bin/env bash
# Monta el proyecto desde cero: genera .env con claves aleatorias y levanta todo.
# Uso: ./scripts/setup.sh          (no toca un .env existente)
#      ./scripts/setup.sh --env    (solo genera el .env, no levanta nada)
set -euo pipefail
cd "$(dirname "$0")/.."

need() { command -v "$1" >/dev/null || { echo "✗ Falta '$1'. Instálalo y vuelve a intentar."; exit 1; }; }
need docker; need openssl
docker compose version >/dev/null 2>&1 || { echo "✗ Falta Docker Compose v2"; exit 1; }

if [ -f .env ]; then
  echo "• .env ya existe: no se modifica"
else
  # Cada "change-me" se reemplaza por una clave aleatoria distinta
  while IFS= read -r line; do
    if [[ "$line" =~ ^([A-Z0-9_]+)=change-me$ ]]; then
      echo "${BASH_REMATCH[1]}=$(openssl rand -hex 32)"
    else
      echo "$line"
    fi
  done < .env.example > .env
  chmod 600 .env
  echo "✓ .env creado con claves aleatorias (permisos 600)"
fi

[ "${1:-}" = "--env" ] && exit 0

echo "• Levantando servicios (la primera vez descarga imágenes, puede tardar)…"
docker compose up -d --build

echo -n "• Esperando a Evolution API"
for _ in $(seq 1 90); do curl -sf -o /dev/null http://localhost:"$(grep -E '^EVOLUTION_PORT=' .env | cut -d= -f2 || echo 7401)" && break; echo -n "."; sleep 2; done; echo
echo -n "• Esperando a Chatwoot"
for _ in $(seq 1 120); do curl -sf -o /dev/null http://localhost:"$(grep -E '^CHATWOOT_PORT=' .env | cut -d= -f2 || echo 7402)"/api && break; echo -n "."; sleep 2; done; echo

docker compose ps --format '  {{.Service}}: {{.Status}}'

cat <<'MSG'

✓ Listo. Próximos pasos:
  1. Vincula WhatsApp:  http://localhost:7401/manager  (API key: grep EVOLUTION_API_KEY .env)
     o:  make qr
  2. Chatwoot:          http://localhost:7402  → crea el administrador
     luego pon CHATWOOT_ACCOUNT_ID y CHATWOOT_API_TOKEN en .env y ejecuta:  make chatwoot
  3. Agente:            en .env pon AGENT=echo (prueba) o AGENT=claude + ANTHROPIC_API_KEY
     (responde a todos los números; para limitarlo: AGENT_ALLOWED_NUMBERS=57300xxxxxxx)
     luego:  make restart-app
  Guía completa: docs/agentes.md
MSG
