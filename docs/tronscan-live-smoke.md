# TronScan live API smoke check

The normal CI suite intentionally mocks TronScan. This keeps builds reproducible and avoids
rate limits or outages in a third-party service. Run this opt-in check manually from a machine
that can reach TronScan before accepting a release.

The check makes up to six read-only requests, validates the response envelope and the fields
consumed by the importer, and prints counts only. It never writes to PostgreSQL or stores response
bodies. If at least one confirmed transaction is returned, it also checks that the transaction
details endpoint returns the requested hash.

## Run

Use Python 3.14 and install the project dependencies:

```bash
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Set `TRONSCAN_API_KEY` in the local `.env` file when you have a key. The key is optional for
the check but TronScan may apply stricter quotas without one. Never commit `.env`.

Run the check with a public TRON address:

```bash
python -m scripts.tronscan_smoke TYourPublicTronAddress
```

Optional parameters:

```bash
python -m scripts.tronscan_smoke TYourPublicTronAddress --days 14 --limit 5
```

A successful run reports one result for each supported endpoint:

- `/api/transaction` — transaction list;
- `/api/asset/transfer` — TRX/TRC10 transfer list (the current response uses `Data`, normalized internally to `data`);
- `/api/token_trc20/transfers` — TRC20/TRC721 transfer list;
- `/api/token_trc1155/transfers` — TRC1155 transfer and Approval event list (only Transfer records enter transfer totals);
- `/api/internal-transaction` — internal transaction list;
- `/api/transaction-info` — transaction details, when the first endpoint returned a record.

The check validates the fields currently read by this project, not every optional field returned by
TronScan. Native TRX records use tokenName "_" and the provider may return an empty optional
tokenInfo object; the importer assigns the protocol's six-decimal SUN precision in this case. Empty arrays are valid responses. A schema mismatch or HTTP error fails the command;
inspect the endpoint documentation and update the importer and its fixtures before retrying.

The provider may mark pagination counters as unreliable with `totalHitsAccurate=false`,
and return `total=-1` or `rangeTotal=-1`. The smoke check treats those values as unavailable
metadata rather than rejecting a valid response envelope. It still validates the returned sample
records. A successful smoke check is a schema/sample check, not proof that the full history was
retrieved.

## Pagination facts verified against TronScan docs

The current endpoint documentation describes `start + limit <= 10000`, a maximum page size of
50, and both `total` and `rangeTotal` response counters for the transaction, TRX/TRC10,
TRC20/TRC721, TRC1155, and internal-transaction endpoints. The service must not treat a capped result as
a complete history; narrow the time range instead.

References:

- [Transaction list](https://docs.tronscan.org/en/api/transactions-and-transfers/transaction-list)
- [TRX and TRC10 transfers](https://mcpdoc.tronscan.org/en/api/transactions-and-transfers/trx-trc10-transfers)
- [TRC20 and TRC721 transfers](https://docs.tronscan.org/en/api/transactions-and-transfers/token-trc20-transfers)
- [TRC1155 transfers](https://docs.tronscan.org/en/api/transactions-and-transfers/token-trc1155-transfers)
- [Internal transactions](https://docs.tronscan.org/en/api/transactions-and-transfers/internal-transaction)
