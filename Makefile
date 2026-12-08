# Root Makefile delegating to backend/infra/Makefile
.PHONY: up down migrate seed test lint openapi

up:
	$(MAKE) -C backend/infra up

down:
	$(MAKE) -C backend/infra down

migrate:
	$(MAKE) -C backend/infra migrate

seed:
	$(MAKE) -C backend/infra seed

test:
	$(MAKE) -C backend/infra test

lint:
	$(MAKE) -C backend/infra lint

openapi:
	$(MAKE) -C backend/infra openapi
