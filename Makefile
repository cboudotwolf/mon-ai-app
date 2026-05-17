.PHONY: up down test lint deploy logs build clean migrate format typecheck security

COMPOSE := docker compose -f docker-compose.yml --env-file .env

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f

build:
	$(COMPOSE) build

test:
	pytest tests/ -v --cov=src --cov-report=term-missing

lint:
	ruff check src/ tests/
	ruff format --check src/ tests/

format:
	ruff check src/ tests/ --fix
	ruff format src/ tests/

typecheck:
	mypy src/

security:
	bandit -r src/ -ll -f txt
	bandit -r src/ -ll -f json -o bandit-report.json

loadtest:
	python -m tests.load_test --base-url http://localhost:8000 --concurrency 50 --duration 30

deploy:
	$(COMPOSE) up -d --build --remove-orphans

migrate:
	alembic upgrade head

clean:
	$(COMPOSE) down -v --rmi local
	docker system prune -f
