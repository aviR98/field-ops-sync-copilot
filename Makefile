.PHONY: run lint test seed eval migrate check

run:
	./venv/bin/uvicorn app.main:app --reload

lint:
	./venv/bin/ruff check .

test:
	./venv/bin/pytest -v

seed:
	./venv/bin/python scripts/generate_enterprise_data.py --count 10000

eval:
	./venv/bin/python evals/run_evals.py

migrate:
	./venv/bin/alembic upgrade head

check: lint test
