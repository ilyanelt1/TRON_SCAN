# TRON_SCAN

Read-only TRON wallet transaction collection and time-range analytics service built with Python 3.14, FastAPI, PostgreSQL 17, SQLAlchemy, and Alembic.

## Security model

- Only public TRON wallet addresses are accepted.
- The application never asks for, stores, or uses wallet private keys or seed phrases.
- TronScan API credentials are server-side configuration and must never be committed.
- Transaction payloads are public chain data; API credentials and upstream response bodies are not exposed in error responses.
- The application is intended for one private operator. Do not expose its API publicly without adding an access-control layer.

## Quick start

```bash
cp .env.example .env
# Optionally add your TronScan API key to TRONSCAN_API_KEY in .env.
docker compose up --build -d
docker compose ps
```

Open the API documentation at http://localhost:8000/docs. PostgreSQL starts first, Alembic migrations run as a one-shot service, then the API and polling worker start.

For non-local access, bind the API only to a specific private VPN/interface IP (never `0.0.0.0` or `::`) and replace the example database password with a generated secret of at least 32 characters. Do not expose PostgreSQL's port publicly. The API has no authentication; only trusted private network clients should be able to reach it. Run the preflight check before starting a non-local deployment:

```bash
openssl rand -hex 32  # copy the output to POSTGRES_PASSWORD in .env
chmod 600 .env
python -m scripts.check_private_config --env-file .env
```

The preflight check accepts loopback binding with the local-development password, but requires a long generated database password for a private-interface bind. Wildcard and public IP binds are rejected.

## API

All datetimes must include a timezone. Use ISO 8601 / RFC 3339 values, preferably UTC with a trailing `Z`.

### Track a wallet

```http
POST /api/v1/wallets/{address}/track
```

### List tracked wallets

```http
GET /api/v1/wallets
```

### Synchronize a historical date/time range

```http
POST /api/v1/wallets/{address}/sync
Content-Type: application/json

{
  "from_date": "2026-12-01T00:00:00Z",
  "to_date": "2026-12-12T23:59:59Z",
  "page_size": 50
}
```

If dates are omitted, the API synchronizes the configured initial lookback period (30 days by default). Synchronization is paginated and idempotent by wallet address + transaction hash. The same request also collects confirmed TRX/TRC10 transfers, TRC20 transfer events, TRC721 events returned by TronScan, and successful contract internal transactions into a normalized transfer table. Requests use TronScan's confirmed-only filters and the importer independently rejects records explicitly marked unconfirmed, reverted, rejected, or unsuccessful. Transaction and transfer checkpoints are stored separately, never move backwards, and advance only after their respective source sets complete. Future end dates are rejected. When `TRONSCAN_TRONGRID_API_KEY` is configured, synchronization also imports confirmed TRC20/TRC721 `Approval` and other non-`Transfer` events from TronGrid into a separate contract-event table with its own checkpoint. The TronGrid key is optional and is never used as the TronScan key.

### Query saved transactions by time

```http
GET /api/v1/wallets/{address}/transactions?from_date=2026-12-01T00:00:00Z&to_date=2026-12-12T23:59:59Z&limit=50&offset=0
```

The date bounds are inclusive. This endpoint queries the local database; synchronize the wallet for the desired interval first. Results are ordered newest first. Pagination is bounded to 50 rows per request. TronScan's transaction-list API limits each page to 50 records and caps the requested offset range at 10,000. If the matching range exceeds that provider window, split the date range into smaller intervals; incomplete intervals are not marked as synchronized.

Each transaction response also decodes the top-level `contractType` into `contract_type_name` and `activity_category`, preserving unknown future values as unclassified activity. Where the transaction-list `contractData` or cached transaction details contain operation parameters, the API exposes safe normalized `operation_details` and a human-readable `operation_summary` for stake/freeze, unfreeze, resource delegation, voting, governance proposals and permission changes. Amounts are labelled in raw SUN units; Stake 2.0 `lock_period` is exposed in blocks; permission output contains only key counts/thresholds and never exposes raw permission keys. Contract target, method name, confirmation and execution result are exposed when TronScan supplies them. The dashboard displays this transaction list separately from normalized transfer events. A smart-contract call that emits token transfers therefore appears once as a parent transaction and separately as one or more transfer events; these are different levels of the same activity and are not added together in transfer analytics.

### Wallet analytics

```http
GET /api/v1/wallets/{address}/analytics?from_date=2026-12-01T00:00:00Z&to_date=2026-12-12T23:59:59Z
```

Returns event counts by direction, exact raw-quantity totals grouped by asset/contract/token, and the 20 most active counterparties. Amounts remain integer raw units; use each asset's `decimals` to interpret them. If legacy rows contain a non-integer or missing amount, `amounts_complete` is false for that asset, the dashboard marks the totals as incomplete, and the raw sum must not be treated as complete. New TRC20 and internal-transfer amounts are validated as non-negative integers during import. The default period is the latest 30 days.

### Query contract events

```http
GET /api/v1/wallets/{address}/contract-events?event_type=Approval&from_date=2026-12-01T00:00:00Z&to_date=2026-12-12T23:59:59Z&limit=50&offset=0
```

This endpoint reads the isolated `wallet_contract_events` table. Approval `value_raw` is an allowance in token base units, not an incoming or outgoing transfer. Transfer records from the TronGrid event feed are intentionally skipped because the existing TronScan transfer pipeline already stores them. Unknown future event types are retained with their raw payload. The endpoint reports `enabled=false` when no TronGrid key is configured.

The TronGrid API key is a separate read-only service credential. The service uses the `TRON-PRO-API-KEY` header and cursor pagination; rate limits and daily quotas are provider-managed.

### Private dashboard

Open http://localhost:8000/dashboard after starting the Compose stack. The dashboard can track a public wallet, run synchronization, and show transfer summaries and recent events. It uses the same API and is intended for local/private access only; the API still has no authentication.

### Query normalized transfers

```http
GET /api/v1/wallets/{address}/transfers?asset_type=trc20&from_date=2026-12-01T00:00:00Z&to_date=2026-12-12T23:59:59Z&limit=50&offset=0
```

The transfer endpoint reads locally stored transfer events and supports the asset filters `trx`, `trc10`, `trc20`, `trc721`, and `trc1155`. It also supports `source=ordinary` (TRX/TRC10, TRC20/TRC721, and TRC1155 provider feeds), `source=internal` (contract internal-value events), `source=other` (unrecognized future sources), or an exact source value (`trx_trc10`, `trc20_trc721`, `trc1155`). The analytics response preserves combined totals and adds `ordinary_events`, `internal_events`, `other_events`, and a `source_breakdown`; these are event counts, not a claim that every possible contract/account activity type is indexed. A TRC721 `token_id` is stored when TronScan includes it in the generic transfer record; the generic list does not guarantee this field. TronScan's dedicated `/api/trc721/transfers` endpoint requires both a contract address and a previously known token ID, so this service does not claim complete NFT token-ID discovery or inventory coverage. Raw token quantities are preserved as strings in `amount_raw`; `decimals` is stored separately so large integer values are never rounded by floating-point conversion. Internal contract transfers are stored with `source=internal` and their underlying asset type. If two otherwise identical events lack a provider event ID, the importer assigns a repeatable occurrence suffix within the fetched result set so both rows are retained without breaking idempotency on the next sync.

The dashboard labels each transfer and asset aggregate with its ingestion source and allows filtering the recent-event table by ordinary or internal source. TRC1155 records are imported separately as `source=trc1155`; only confirmed successful `event_type=Transfer` events are counted. TRC1155's `tokenInfo.tokenType` is the token contract's registered type and can differ from the endpoint standard (for example, a TRC1155 transfer record may report `trc721` there); the importer uses the dedicated endpoint's `contract_type` and does not infer the standard from `tokenInfo.tokenType`. The feed also contains `Approval` events, which are deliberately excluded from transfer totals. Other contract logs such as Approval, and account actions such as staking or resource delegation, are not treated as transfers by this version.

### Transaction details

```http
GET /api/v1/wallets/{address}/transactions/{tx_hash}/details
```

Full transaction details are fetched from TronScan on first request and cached in PostgreSQL. The transaction must already exist in the selected wallet's local transaction history.

### Health

- `GET /health/live` — process liveness.
- `GET /health/ready` — database connectivity readiness.

## Automatic monitoring

The separate worker polls active tracked wallets every 60 seconds by default. It re-reads a five-minute overlap before the last successful synchronization timestamp to avoid missing transactions around boundaries; duplicate records are ignored by the database unique constraint. New wallets receive a 30-day initial lookback by default.

Configuration is available through `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRONSCAN_API_KEY` | empty | Optional TronScan API key |
| `TRONSCAN_TRONGRID_API_KEY` | empty | Optional dedicated TronGrid API key for Approval and other non-Transfer events |
| `TRONSCAN_TRONGRID_API_BASE_URL` | `https://api.trongrid.io` | TronGrid V1 indexed API base URL |
| `TRONSCAN_TRONGRID_PAGE_SIZE` | 200 | Cursor-based event history page size (maximum 200) |
| `TRONSCAN_DATABASE_URL` | local PostgreSQL URL | Database connection |
| `TRONSCAN_WORKER_INTERVAL_SECONDS` | 60 | Polling interval |
| `TRONSCAN_INITIAL_SYNC_LOOKBACK_DAYS` | 30 | Initial history window |
| `TRONSCAN_MAX_SYNC_PAGES` | 200 | Safety cap per synchronization |
| `TRONSCAN_MAX_PAGE_SIZE` | 50 | Maximum API page size |

## Database backups

Create and restore PostgreSQL backups with the scripts in `scripts/`. See the [backup and restore guide](docs/backup-restore.md) before restoring a database.

## Local development

Use Python 3.14:

```bash
python -m venv .venv
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

For local tests, the test suite uses an isolated SQLite database. For running the service locally, start PostgreSQL and apply migrations:

```bash
alembic upgrade head
uvicorn app.main:app --reload
python -m app.worker
```

## Quality gates

CI checks Ruff linting and formatting, strict mypy typing, pytest branch coverage (minimum 85%), Bandit, pip-audit, YAML lint, Docker image build, Compose configuration, PostgreSQL migration upgrade/downgrade/re-upgrade, and secret scanning. The CI suite mocks TronScan network responses; validate API quota and live response compatibility in staging before production. The importer is not yet a substitute for a full NFT inventory index: generic TRC721 records without a token ID remain identifiable by contract and transaction only.


## MVP release checklist

The acceptance gate for the first personal-use release is documented in
[docs/release-checklist.md](docs/release-checklist.md). Do not tag `0.0.1a` based on CI alone:
the live TronScan smoke check, real-wallet comparison and isolated PostgreSQL restore test are
manual release gates.


## Live-provider checks

- [Manual TronScan API smoke check](docs/tronscan-live-smoke.md)
- [Live-wallet end-to-end verification](docs/live-wallet-e2e.md)

The E2E command uses a temporary in-memory SQLite database and never writes to the configured
PostgreSQL database.
