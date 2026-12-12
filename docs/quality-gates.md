# CI quality gates

The pull-request workflow is intentionally split into independent jobs so failures are easy to diagnose.

| Gate | What it checks |
| --- | --- |
| Ruff | Python lint rules and import hygiene |
| Ruff format | Stable, consistent Python formatting |
| yamllint | GitHub Actions and Compose YAML |
| mypy | Strict static typing for the application |
| pytest + coverage | API behavior, upstream failures, edge cases, and branch coverage |
| Bandit | Common Python security defects |
| pip-audit | Known vulnerabilities in installed runtime dependencies |
| Docker build | Container buildability from a clean checkout |

A successful pipeline means the code passed these automated checks. It does not prove that the external TronScan service is available or that every account has the same API quota. Verify integration behavior in a controlled environment before production deployment.
