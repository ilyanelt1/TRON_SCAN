# TRON_SCAN

Read-only TRON wallet analytics service built with Python 3.14 and FastAPI.

## Security model

- The application accepts public TRON wallet addresses only.
- It does not request, store, or use wallet private keys or seed phrases.
- TronScan API credentials are server-side configuration and must never be committed.
- Upstream errors are mapped to controlled responses; credentials and upstream response bodies are not exposed.

## Quick start

```bash
cp .env.example .env
# Set TRONSCAN_API_KEY in .env if required by your TronScan API plan.
docker compose up --build
```

Open the API documentation at http://localhost:8000/docs.

## Endpoints

- `GET /health/live` — process liveness.
- `GET /health/ready` — application readiness.
- `GET /api/v1/wallets/{address}/transactions?limit=20&start=0` — public wallet transaction history.

Wallet addresses are validated as Base58 TRON addresses. Pagination is bounded. The first release reads directly from TronScan; persistent storage, background synchronization, and graph analytics are planned follow-up stages.

## Local development

```bash
python -m venv .venv
# Activate the virtual environment, then:
python -m pip install -r requirements-dev.txt
uvicorn app.main:app --reload
pytest --cov=app --cov-branch
ruff check .
ruff format --check .
mypy app
bandit -q -r app
pip-audit -r requirements.txt
yamllint .github/workflows compose.yaml
```

## CI gates

Pull requests to `main` run linting, formatting, strict type checking, tests with an 85% coverage threshold, Bandit, dependency vulnerability auditing, YAML linting, and a Docker image build. A green CI run is required evidence for merging, but does not replace staging verification against the live TronScan API.
