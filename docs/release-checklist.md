# TRON_SCAN 0.0.1a — MVP release checklist

This checklist defines the acceptance gate for the first personal-use MVP release. The service is
a private, read-only TRON wallet history tracker. It does not custody assets and must never request
wallet private keys or seed phrases.

## Scope of 0.0.1a

Included:
- Add and list public TRON wallet addresses.
- Import confirmed TRON transaction history and supported TRX/TRC10, TRC20/TRC721 and internal
  transfer events from TronScan.
- Store history in PostgreSQL and make repeated synchronization idempotent.
- Filter saved records by an inclusive, timezone-aware date range.
- Show a private dashboard and exact raw-quantity analytics by asset.
- Run a background polling worker.
- Run as a local/private Docker Compose deployment with documented database backup and restore.

Explicitly out of scope:
- Wallet connection, signing, custody, private keys or seed phrases.
- User registration, multi-tenant access control or public hosted API.
- Guaranteed NFT inventory/token-ID discovery beyond fields returned by the supported generic
  TronScan endpoints.
- Financial advice, price feeds, market valuation or trade execution.

## Required checks before tagging

### Source and CI
- [ ] All MVP issues intended for this release are closed or explicitly re-scoped.
- [ ] PRs are merged to `main`; no release work is shipped from an unmerged feature branch.
- [ ] Latest commit on `main` has a green CI run across all jobs.
- [ ] Ruff lint/format, mypy, pytest branch coverage, Bandit, pip-audit and secret scan pass.
- [ ] Docker image builds and `docker compose config --quiet` passes.
- [ ] PostgreSQL 17 migration upgrade, downgrade/re-upgrade and advisory-lock integration checks pass.

### TronScan contract and history correctness
- [ ] Run the opt-in live API smoke check against at least one public address with a known history.
- [ ] Run the live-wallet E2E command against an address with known activity and retain its redacted idempotency report.
- [ ] Verify transaction, TRX/TRC10, TRC20/TRC721 and internal-transfer endpoint response shapes.
- [ ] Verify API rate-limit/temporary failure behavior and that permanent client errors are not retried.
- [ ] Verify an empty wallet and an address with multiple pages.
- [ ] Verify historical pagination and the provider 10,000-record window; split dense time ranges
  rather than marking truncated results complete.
- [ ] Run the same date range twice and confirm that no duplicate rows are created.
- [ ] Restart the worker during/after sync and verify that the next run resumes from the stored
  checkpoints with the intended overlap.
- [ ] Compare representative transaction hashes, timestamps, directions and raw amounts with
  TronScan. Record any differences and resolve them before release.

### Product and deployment
- [ ] Add a wallet from the dashboard, synchronize it, filter by dates and inspect its recent events.
- [ ] Verify incoming, outgoing and self-transfer classification.
- [ ] Verify raw values remain exact for tokens with different decimals.
- [ ] Verify empty, loading and error states in the dashboard.
- [ ] Confirm API and dashboard bind to localhost/private access by default.
- [ ] Confirm PostgreSQL is not published to the host/network.
- [ ] Replace example credentials before any non-local deployment; never commit `.env`.
- [ ] Verify readiness and liveness endpoints.
- [ ] Confirm the CI PostgreSQL backup/restore integration job passed on the release commit.
- [ ] Create a real deployment backup and verify a restore into an isolated database before upgrading the live instance.
- [ ] Verify that tracked wallets, transactions, transfers and checkpoints are present after restore.
- [ ] Confirm logs do not reveal API credentials or secrets.

### Release artifact
- [ ] Update the application/package version consistently to `0.0.1a` (or its valid package
  version representation) and document the release date.
- [ ] Confirm README setup, configuration, backup/restore, troubleshooting and scope statements.
- [ ] Create an annotated Git tag `0.0.1a` on the accepted `main` commit.
- [ ] Publish concise release notes listing included functionality, known limitations and recovery
  instructions.

## Release record

| Field | Value |
| --- | --- |
| Release | `0.0.1a` |
| Branch | `main` |
| Accepted commit | _fill after final approval_ |
| CI run | _link the successful run_ |
| Live smoke check | _link the result / record date and address label_ |
| Backup/restore test | _record date and result_ |
| Known limitations | _list any accepted limitations_ |

Do not create the release tag while any required check above is incomplete. A green CI run alone
does not prove that the external provider contract, a real-wallet history comparison or database
recovery has been tested.
