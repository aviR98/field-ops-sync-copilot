.PHONY: run lint test seed demo-seed eval migrate ui-test security check

run:
	./venv/bin/uvicorn app.main:app --reload

lint:
	./venv/bin/ruff check .

test:
	./venv/bin/pytest -v

seed:
	./venv/bin/python scripts/generate_enterprise_data.py --count 10000

demo-seed:
	./venv/bin/python scripts/seed_live_demo.py --count 15 --extract

eval:
	./venv/bin/python evals/run_evals.py

migrate:
	./venv/bin/alembic upgrade head

ui-test:
	cd frontend && npm test

security:
	./venv/bin/ruff check --select S .
	./venv/bin/pytest tests/test_security_hardening.py -v

check: lint test
