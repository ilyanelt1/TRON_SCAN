# Live-wallet end-to-end verification

The regular CI suite uses mocked provider responses. This manual check exercises the actual flow
against TronScan without writing to the application's configured PostgreSQL database.

It creates a temporary in-memory SQLite database, tracks the supplied public address, runs both
transaction and transfer synchronization, repeats the same range, and verifies that the repeated
run inserts no duplicates. The report contains counts and only the last six characters of the
address; it does not print raw API responses.

## Run

Use Python 3.14 and install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Set `TRONSCAN_API_KEY` in your local `.env` when you have one. Never commit `.env`.

Run against an address you control or have permission to inspect:

```bash
python -m scripts.tronscan_e2e TYourPublicTronAddress --days 30
```

The check makes requests to transaction, TRX/TRC10, TRC20/TRC721, TRC1155 and internal-transaction
endpoints, then repeats the same calls to test idempotency. Choose a time interval in which the
address has known activity; an empty address can verify endpoint availability but cannot validate
transaction normalization against a meaningful sample.

A successful report must show transaction and transfer checkpoints advanced, second-run inserted
counts equal to zero, stored record counts, and `idempotency: passed`.

This is a manual live integration check, not a GitHub Actions job: provider downtime and rate
limits must not make ordinary CI flaky. Save the report with the release test record, but do not
publish full wallet addresses or raw provider payloads.


## Provider pagination caveats

TronScan may return unreliable count metadata for some address/time-filter combinations. In
particular, `totalHitsAccurate=false` and `total=-1` / `rangeTotal=-1` mean the counters are
unavailable, not that the endpoint failed. The importer continues using the actual page length.
A short page terminates pagination; if its count disagrees with the reported total, the importer
emits a warning. A full page continues by offset, and the 10,000-record safety limit still blocks
an incomplete checkpoint.


## Per-source diagnostics

The E2E report now includes `source_sync_status` for transactions, TRX/TRC10, TRC20/TRC721,
TRC1155, and internal transactions. For each completed source:

- `fetched` is the number of records returned by the provider;
- `normalized` is the number of importer records after filtering/expansion;
- `inserted` is the number of new database rows from the latest successful attempt;
- `state` is `success`, `failed`, or `running`.

When an attempt is running or failed, the current-attempt counts are `null`; the previous
successful counters remain available as `last_success_fetched`, `last_success_normalized`,
and `last_success_inserted`, together with the last successful time window. A failed request
must never be interpreted as a successful empty result.

A successful internal source with `fetched: 0` means the provider returned an empty page for that
time range. `not_synced` means no successful attempt has been recorded. These states must not be
treated as equivalent. Contract event sync is reported separately and is `disabled_missing_api_key`
when `TRONSCAN_TRONGRID_API_KEY` is not configured.

The live API also exposes `GET /api/v1/wallets/{address}/sync-status`. CSV exports include
`sync_status` rows so an empty source can be distinguished from an unattempted or disabled source.
