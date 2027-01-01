.PHONY: help up down logs build test clean delete-account deploy infra services migrate

# Default target
help:
	@echo "Wi MVP - Available commands:"
	@echo "  make up          - Start all services"
	@echo "  make down        - Stop all services"
	@echo "  make logs        - View logs"
	@echo "  make build       - Build all images"
	@echo "  make test        - Run the Python tests CI runs (needs NUDGES_TEST_DATABASE_URL for DB tests)"
	@echo "  make clean       - Clean up volumes and containers"
	@echo "  make infra       - Start only infrastructure (PostgreSQL, Neo4j, Redis)"
	@echo "  make services    - Start all application services"
	@echo "  make delete-account PHONE=<number> - Delete everything for a phone number in production"
	@echo "  make deploy [SERVICES=\"wi-web-service ...\"] - Deploy to production from an up-to-date main only"

# Start all services
up:
	docker-compose up -d --build

# Start only infrastructure
infra:
	docker-compose up -d postgres neo4j redis

# Start all application services
services:
	docker-compose --profile services up -d

# Stop all services
down:
	docker-compose down

# View logs
logs:
	docker-compose logs -f

# View specific service logs
logs-%:
	docker-compose logs -f $*

# Build all images
build:
	docker-compose build

# Run tests: the same directories as CI's pytest step (.github/workflows/tests.yml).
# Runs on the host, with every package installed editable (see README).
TEST_DIRS = wi_common/tests wi_connectors/tests wi_connectors/wi_linkedin/tests llm_gateway/tests wi_meta/tests \
	wi_consumers/wi_nudges/tests wi_consumers/wi_rag/tests wi_consumers/wi_rag/answer/tests \
	wi_consumers/wi_personfinder/tests wi_super_root/tests wi_expert/tests wi_super_root/criticality/tests tests_e2e
test:
	python -m pytest -q $(TEST_DIRS)

# Clean up
clean:
	docker-compose down -v
	docker system prune -f

# Reset database
reset-db:
	docker-compose exec postgres psql -U wi_user -d wi -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
	docker-compose exec ingestion-pipeline alembic -c /wi_common/db/alembic.ini upgrade head

# Run migrations
migrate:
	docker-compose run --rm ingestion-pipeline alembic -c /wi_common/db/alembic.ini upgrade head

# Create new migration
migration:
	docker-compose run --rm ingestion-pipeline alembic -c /wi_common/db/alembic.ini revision --autogenerate -m "$(msg)"

# Run specific service in foreground
run-%:
	docker-compose run --rm --service-ports $*

# Open shell in service
shell-%:
	docker-compose exec $* bash

# Database shell
psql:
	docker-compose exec postgres psql -U wi_user -d wi

# Neo4j shell
cypher:
	docker-compose exec neo4j cypher-shell -u neo4j -p password

# Redis CLI
redis-cli:
	docker-compose exec redis redis-cli

# Delete everything for a phone number in production (scripts/delete_account.sh)
delete-account:
	@test -n "$(PHONE)" || (echo "usage: make delete-account PHONE=<number>"; exit 1)
	@scripts/delete_account.sh "$(PHONE)"

# Deploy to production, only from a clean, up-to-date main (scripts/deploy.sh)
deploy:
	@scripts/deploy.sh $(SERVICES)
