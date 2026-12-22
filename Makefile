# Local development. Settings come from .env (copy .env.example).
-include .env
export

PY := uv run python

.PHONY: install env-hosted db data plm tracker tunnel seed scenario-new-po nightly test

install:          ## virtualenv + dependencies
	uv sync

env-hosted:       ## hosted Postgres: strong role passwords + API keys, role URLs from ADMIN_DATABASE_URL
	$(PY) -m scripts.hosted_env

db:              ## drop and recreate the plm and erp databases, roles and schemas
	$(PY) -m scripts.bootstrap_db

data:             ## generate and load synthetic PLM + ERP data (clears app tables)
	$(PY) -m scripts.generate_data

plm:              ## PLM service on :8001
	uv run uvicorn plm_service.main:app --port 8001 --reload

tracker:          ## tracker service on :8000
	uv run uvicorn tracker.api:app --port 8000 --reload

tunnel:           ## public HTTPS URL for the tracker (needs `ngrok config add-authtoken` once)
	ngrok http 8000 --log stdout --log-format logfmt

seed:             ## first recompute + decision history (needs `make plm` running)
	$(PY) -m scripts.seed_demo

scenario-new-po:  ## a buyer orders rev A of a part that ECO-1044 obsoleted
	$(PY) -m scripts.scenario_new_po

nightly:          ## run the nightly job from the command line and print the digest
	$(PY) -m tracker nightly

test:             ## pytest in throwaway databases on a LOCAL Postgres (TEST_ADMIN_DATABASE_URL)
	uv run pytest
