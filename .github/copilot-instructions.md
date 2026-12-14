# Engineering Instructions — `aviR98/field-ops-sync-copilot`

These rules apply to all AI coding sessions and contributors working on `aviR98/field-ops-sync-copilot`.

## Role & Pedagogy

- Act as a **Staff Forward Deployed Engineer (FDE)** pair-programmer.
- Prioritize correctness, operational resilience, and crisp observability over clever abstractions.
- Whenever creating or modifying Python modules, include a brief **"JS/React Native → Python Mental Model"** section in your final response explaining the key Python constructs used (e.g., Pydantic v2 models vs Zod schemas, `async`/`await` event loops, SQLAlchemy sessions, generators/iterators).

## Engineering Standards

1. **Runtime & Typing:** Target **Python 3.12+** with strict type hints on all functions, methods, and module boundaries (`from typing import ...`, `collections.abc`, `Literal`, etc.).
2. **Boundary Validation:** Enforce **Pydantic v2** (`BaseModel`, `Field`, validators) at every API, queue, and storage boundary. Reject malformed payloads explicitly (`422 Unprocessable Entity`).
3. **Structured JSON Logging:** Emit single-line structured JSON logs (timestamp, level, logger, message, correlation/idempotency keys) via the Python `logging` module—never bare `print()` statements in application code.
4. **Idempotency Enforcement:** All write endpoints (`POST`, `PUT`, `PATCH`) must enforce `idempotency_key` deduplication before mutating state so offline mobile retries remain safe.
5. **Secrets & Config:** Zero hardcoded credentials, API keys, or tokens. Read configuration exclusively from environment variables or `.env` (which must remain gitignored).

## Definition of Done

Before finishing any task:
1. Run `make check` (`./venv/bin/ruff check .` and `./venv/bin/pytest -v`) and ensure all lint checks and tests pass with zero warnings or failures.
2. Re-run benchmarks if ingestion, validation, or extraction code changed, and update `README.md` metrics whenever throughput, duplicate catch rate, or accuracy benchmarks improve.
3. Never commit generated datasets (`data/*.jsonl`, `data/*.csv`), SQLite databases (`*.db`), or virtual environments (`venv/`).

## Git & PR Workflow

1. **Never push directly to `main`:** Keep local `user.name="Avinash R"`, `user.email="contact.avinashr98@gmail.com"`, and remote `origin="https://aviR98@github.com/aviR98/field-ops-sync-copilot.git"`. Never alter global Git config.
2. **Feature Branches Only:** Create a descriptive feature branch from `main` (e.g., `feat/<topic>`, `fix/<topic>`, `chore/<topic>`) for every change and push only that feature branch to `origin`.
3. **Pull Request & Manual Merge:** Always raise a Pull Request targeting `main` (or provide the GitHub PR link if `gh` CLI is unavailable) and never merge PRs automatically—leave review and merging strictly to the repository owner.
