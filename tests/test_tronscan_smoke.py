from __future__ import annotations

import pytest

from scripts.tronscan_smoke import _validate_page


def test_validate_page_accepts_empty_response() -> None:
    records, total, range_total = _validate_page(
        "transactions",
        {"data": [], "total": 0, "rangeTotal": 0},
        "data",
    )

    assert records == []
    assert total == 0
    assert range_total == 0


def test_validate_page_accepts_capped_total_below_range_total() -> None:
    records, total, range_total = _validate_page(
        "transactions",
        {
            "data": [{"hash": "a" * 64, "timestamp": 1_800_000_000_000}],
            "total": 10_000,
            "rangeTotal": 25_000,
        },
        "data",
    )

    assert len(records) == 1
    assert total == 10_000
    assert range_total == 25_000


@pytest.mark.parametrize(
    "payload",
    [
        {"data": []},
        {"data": [], "total": -1, "rangeTotal": 0},
        {"data": [], "total": True, "rangeTotal": 0},
        {"data": [], "total": 0, "rangeTotal": "0"},
        {"data": [None], "total": 1, "rangeTotal": 1},
    ],
)
def test_validate_page_rejects_invalid_envelope(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _validate_page("transactions", payload, "data")


def test_validate_page_rejects_malformed_transaction() -> None:
    with pytest.raises(ValueError, match="hash"):
        _validate_page(
            "transactions",
            {"data": [{"timestamp": 1_800_000_000_000}], "total": 1, "rangeTotal": 1},
            "data",
        )


def test_validate_page_rejects_invalid_trc20_token_metadata() -> None:
    record = {
        "transaction_id": "a" * 64,
        "block_ts": 1_800_000_000_000,
        "from_address": "Tfrom",
        "to_address": "Tto",
        "contract_address": "Tcontract",
        "contract_type": "trc20",
        "event_type": "Transfer",
        "quant": "100",
        "tokenInfo": {"tokenId": "Tcontract", "tokenAbbr": "TOK"},
    }
    with pytest.raises(ValueError, match="tokenName"):
        _validate_page(
            "trc20_trc721",
            {"token_transfers": [record], "total": 1, "rangeTotal": 1},
            "token_transfers",
        )
