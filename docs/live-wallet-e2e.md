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
