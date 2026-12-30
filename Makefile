.DEFAULT_GOAL := help
.PHONY: help setup env up down restart restart-app logs ps qr state chatwoot test handoffs web web-dev carta

help: ## Muestra esta ayuda
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup: ## Primera vez: genera .env con claves y levanta todo
	@./scripts/setup.sh

env: ## Solo genera el .env (si no existe)
	@./scripts/setup.sh --env

up: ## Levanta los servicios
	docker compose up -d --build

down: ## Detiene los servicios (conserva los datos)
	docker compose down

restart: ## Reinicia todo
	docker compose restart

restart-app: ## Reconstruye y reinicia solo la app (tras cambiar .env o código)
	docker compose up -d --build app

logs: ## Logs de la app en vivo
	docker compose logs -f app

ps: ## Estado de los servicios
	docker compose ps

qr: ## Genera y abre el QR para vincular WhatsApp
	uv run evo qr && (open qr.png 2>/dev/null || xdg-open qr.png 2>/dev/null || echo "Abre qr.png")

state: ## Estado de la conexión de WhatsApp
	uv run evo state

chatwoot: ## Conecta la instancia con Chatwoot (usa CHATWOOT_* del .env)
	uv run evo chatwoot

handoffs: ## Chats atendidos por un humano (bot en silencio)
	@curl -s -H "X-API-Key: $$(grep -E '^APP_API_KEY=' .env | cut -d= -f2)" localhost:7400/handoff; echo

web: ## Compila la web (solo si corres la app fuera de docker)
	cd frontend && npm ci && npm run build

web-dev: ## Web con recarga en vivo en :5173 (usa la API de :7400)
	cd frontend && npm install && npm run dev

carta: ## Carga carta/carta.json en la app (solo lo que falte) y oculta los productos de ejemplo
	uv run python scripts/importar_carta.py --ocultar-ejemplo

test: ## Ejecuta las pruebas
	uv run pytest -q
