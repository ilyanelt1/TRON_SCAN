from datetime import UTC, datetime

import pytest

from app.models import Wallet
from scripts.tronscan_e2e import _report

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"


def test_live_e2e_report_requires_completed_checkpoints_and_idempotency() -> None:
    now = datetime.now(UTC)
    wallet = Wallet(
        address=ADDRESS,
        last_synced_at=now,
        transfers_synced_at=now,
    )

    result = _report(
        ADDRESS,
        30,
        (2, 2),
        (3, 3),
        (2, 0),
        (3, 0),
        2,
        3,
        wallet,
    )

    assert result["idempotency"] == "passed"
    assert result["transactions"]["stored"] == 2
    assert result["transfers"]["stored"] == 3


def test_live_e2e_report_rejects_duplicate_transaction_inserts() -> None:
    now = datetime.now(UTC)
    wallet = Wallet(
        address=ADDRESS,
        last_synced_at=now,
        transfers_synced_at=now,
    )

    with pytest.raises(RuntimeError, match="transaction synchronization inserted duplicate"):
        _report(ADDRESS, 30, (2, 2), (3, 3), (2, 1), (3, 0), 3, 3, wallet)


def test_live_e2e_report_rejects_missing_transfer_checkpoint() -> None:
    wallet = Wallet(address=ADDRESS, last_synced_at=datetime.now(UTC))

    with pytest.raises(RuntimeError, match="checkpoints were not advanced"):
        _report(ADDRESS, 30, (2, 2), (3, 3), (2, 0), (3, 0), 2, 3, wallet)
