# Contributing

## Development environment

Use Python 3.14. Create a virtual environment and install the development dependencies:

```bash
python -m venv .venv
python -m pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` and provide a TronScan API key only when your API access requires one. Never commit `.env`, API keys, wallet private keys, or seed phrases.

## Required checks

Run these commands before opening a pull request:

```bash
ruff check .
ruff format --check .
mypy app
python -m pytest --cov=app --cov-branch
bandit -q -r app
pip-audit -r requirements.txt
yamllint .github/workflows compose.yaml
docker compose build
```

Pull requests must pass the GitHub Actions CI workflow. Do not lower coverage or disable a security check to hide a defect; add or update tests and document justified exceptions.

## Pull request scope

Keep changes focused. Add tests for normal responses, invalid input, upstream failures, and edge cases. Keep TronScan credentials server-side and never add code that asks for wallet signing keys.
