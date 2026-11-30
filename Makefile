ENV_FILE ?= env/.env
COMPOSE = docker compose --env-file "$(ENV_FILE)"

.PHONY: up run clean check-env

up: check-env
	$(COMPOSE) up -d --build --wait james

run: check-env
	@$(COMPOSE) exec -T james python -m james /data/input/james-challenge.json --backend llm

clean: check-env
	$(COMPOSE) down --remove-orphans

check-env:
	@test -f "$(ENV_FILE)" || { echo "Fehler: $(ENV_FILE) fehlt. Vorlage: env/.env.example" >&2; exit 1; }
