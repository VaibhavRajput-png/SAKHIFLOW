COMPOSE = docker compose -f docker-compose.yml
BACKEND_DIR = ..

.PHONY: up down migrate seed test lint openapi

up:
	$(COMPOSE) up -d --build
	@echo "Waiting for Postgres health..."
	$(COMPOSE) exec -T postgres sh -c 'until pg_isready -U sakhiflow -d sakhiflow; do sleep 1; done'

down:
	$(COMPOSE) down -v

migrate:
	$(COMPOSE) exec -T api alembic upgrade head

seed:
	$(COMPOSE) exec -T api python -m app.db.seed

test:
	$(COMPOSE) exec -T api pytest

lint:
	cd $(BACKEND_DIR) && python -m ruff check app tests

openapi:
	cd $(BACKEND_DIR) && python -m app.scripts.export_openapi
