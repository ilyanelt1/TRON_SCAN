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


def test_validate_page_accepts_trc1155_transfer_and_approval_records() -> None:
    common = {
        "block_ts": 1_800_000_000_000,
        "from_address": "Tfrom",
        "to_address": "Tto",
        "contract_address": "T1155Contract",
        "quant": "0",
        "contract_type": "trc1155",
        "confirmed": True,
        "contractRet": "SUCCESS",
        "finalResult": "SUCCESS",
        "revert": False,
        "tokenInfo": {
            "tokenId": "T1155Contract",
            "tokenAbbr": "NFT",
            "tokenName": "Multi Token",
            "tokenDecimal": 0,
            # The registered token type can differ from the transfer endpoint standard.
            "tokenType": "trc721",
        },
    }
    records, total, range_total = _validate_page(
        "trc1155",
        {
            "token_transfers": [
                {
                    **common,
                    "transaction_id": "a" * 64,
                    "token_id": "42",
                    "event_type": "Transfer",
                },
                {
                    **common,
                    "transaction_id": "b" * 64,
                    "token_id": "42",
                    "event_type": "Approval",
                    "approval_amount": "0",
                },
            ],
            "total": 2,
            "rangeTotal": 2,
        },
        "token_transfers",
    )

    assert len(records) == 2
    assert total == 2
    assert range_total == 2


def test_validate_page_rejects_trc1155_record_without_token_id() -> None:
    record = {
        "transaction_id": "a" * 64,
        "block_ts": 1_800_000_000_000,
        "from_address": "Tfrom",
        "to_address": "Tto",
        "contract_address": "Tcontract",
        "contract_type": "trc1155",
        "event_type": "Transfer",
        "quant": "1",
        "tokenInfo": {
            "tokenId": "Tcontract",
            "tokenAbbr": "NFT",
            "tokenName": "Multi Token",
            "tokenDecimal": 0,
            "tokenType": "trc721",
        },
    }
    with pytest.raises(ValueError, match="token_id"):
        _validate_page(
            "trc1155",
            {"token_transfers": [record], "total": 1, "rangeTotal": 1},
            "token_transfers",
        )


def test_validate_page_accepts_inaccurate_provider_counts() -> None:
    records, total, range_total = _validate_page(
        "internal",
        {
            "data": [],
            "total": -1,
            "rangeTotal": -1,
            "totalHitsAccurate": False,
        },
        "data",
    )

    assert records == []
    assert total is None
    assert range_total is None


def test_validate_page_accepts_one_accurate_count() -> None:
    records, total, range_total = _validate_page(
        "transactions",
        {
            "data": [{"hash": "a" * 64, "timestamp": 1_800_000_000_000}],
            "total": 1,
        },
        "data",
    )

    assert len(records) == 1
    assert total == 1
    assert range_total is None


def test_validate_internal_record_accepts_token_id_from_parent_token_list() -> None:
    record = {
        "hash": "a" * 64,
        "internal_hash": "b" * 64,
        "timestamp": 1_800_000_000_000,
        "from": "Tfrom",
        "to": "Tto",
        "token_list": {
            "token_id": "_",
            "call_value": 750000,
            "tokenInfo": {
                "tokenAbbr": "TRX",
                "tokenName": "TRON",
                "tokenDecimal": 6,
                "tokenType": "trc10",
            },
        },
        "valueInfoList": [
            {
                "callValue": 750000,
                "tokenInfo": {
                    "tokenAbbr": "TRX",
                    "tokenName": "TRON",
                    "tokenDecimal": 6,
                    "tokenType": "trc10",
                },
            }
        ],
    }

    records, total, range_total = _validate_page(
        "internal",
        {"data": [record], "total": 1, "rangeTotal": 1},
        "data",
    )

    assert records == [record]
    assert total == 1
    assert range_total == 1



def test_validate_page_accepts_native_trx_with_empty_optional_token_info() -> None:
    record = {
        "transactionHash": "a" * 64,
        "timestamp": 1_800_000_000_000,
        "transferFromAddress": "Tfrom",
        "transferToAddress": "Tto",
        "amount": 1_500_000,
        "tokenName": "_",
        "contractRet": "SUCCESS",
        "finalResult": "SUCCESS",
        "confirmed": True,
        "tokenInfo": {},
    }

    records, total, range_total = _validate_page(
        "trx_trc10",
        {"data": [record], "total": 1, "rangeTotal": 1},
        "data",
    )

    assert records == [record]
    assert total == 1
    assert range_total == 1
