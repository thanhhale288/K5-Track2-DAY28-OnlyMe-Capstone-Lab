ENV_FILE ?= .env
PY ?= python3
PROFILES = --profile core --profile agents --profile data --profile observability
COMPOSE = docker compose --env-file $(ENV_FILE) $(PROFILES)

.PHONY: up down ps logs bootstrap test core-check clean

up:
	$(COMPOSE) up -d --build
	$(PY) scripts/bootstrap.py

bootstrap:
	$(PY) scripts/bootstrap.py

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v

ps:
	$(COMPOSE) ps -a

logs:
	$(COMPOSE) logs --tail 80

test:
	$(PY) tests/acceptance.py

core-check:
	bash tests/cp1-check.sh
