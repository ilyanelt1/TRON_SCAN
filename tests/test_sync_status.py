from datetime import UTC, datetime, timedelta

from app.database import SessionLocal
from app.repository import track_wallet
from app.sync_status import record_source_sync_status

ADDRESS = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"


def test_failed_attempt_does_not_look_like_a_successful_empty_source() -> None:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)

    with SessionLocal() as session:
        track_wallet(session, ADDRESS)
        record_source_sync_status(
            session,
            ADDRESS,
            "internal",
            "success",
            from_timestamp=start_ms,
            to_timestamp=end_ms,
            fetched=5,
            normalized=4,
            inserted=3,
        )
        record_source_sync_status(
            session,
            ADDRESS,
            "internal",
            "running",
            from_timestamp=start_ms,
            to_timestamp=end_ms,
        )
        record_source_sync_status(
            session,
            ADDRESS,
            "internal",
            "failed",
            from_timestamp=start_ms,
            to_timestamp=end_ms,
            error=RuntimeError("provider unavailable"),
        )

        wallet = session.get(__import__("app.models", fromlist=["Wallet"]).Wallet, ADDRESS)
        assert wallet is not None
        status = wallet.source_sync_status["internal"]

    assert status["state"] == "failed"
    assert status["fetched"] is None
    assert status["normalized"] is None
    assert status["inserted"] is None
    assert status["last_success_fetched"] == 5
    assert status["last_success_normalized"] == 4
    assert status["last_success_inserted"] == 3
    assert status["last_error_type"] == "RuntimeError"
