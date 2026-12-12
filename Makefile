.PHONY: run lint test seed check

run:
	./venv/bin/uvicorn app.main:app --reload

lint:
	./venv/bin/ruff check .

test:
	./venv/bin/pytest -v

seed:
	./venv/bin/python scripts/generate_enterprise_data.py --count 10000

check: lint test
