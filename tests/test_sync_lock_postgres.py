import pytest

from app.database import engine
from app.sync_lock import SyncAlreadyRunning, wallet_sync_lock

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="PostgreSQL advisory lock integration test",
)


def test_postgres_advisory_lock_serializes_sync_for_one_wallet() -> None:
    address = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"

    with wallet_sync_lock(engine, address):
        with pytest.raises(SyncAlreadyRunning):
            with wallet_sync_lock(engine, address):
                pytest.fail("a second connection must not acquire the wallet lock")

    with wallet_sync_lock(engine, address):
        pass
