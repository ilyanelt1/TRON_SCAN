from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256

from sqlalchemy import Engine, text


class SyncAlreadyRunning(Exception):
    """Raised when another process is already synchronizing this wallet."""


def _wallet_lock_id(address: str) -> int:
    digest = sha256(f"tron-scan:wallet-sync:{address}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


@contextmanager
def wallet_sync_lock(engine: Engine, address: str) -> Iterator[None]:
    """Hold a PostgreSQL session-level advisory lock for one wallet sync."""
    if engine.dialect.name != "postgresql":
        yield
        return

    lock_id = _wallet_lock_id(address)
    with engine.connect() as connection:
        acquired = connection.execute(
            text("SELECT pg_try_advisory_lock(:lock_id)"),
            {"lock_id": lock_id},
        ).scalar_one()
        connection.commit()
        if not acquired:
            raise SyncAlreadyRunning(f"wallet {address} is already being synchronized")

        try:
            yield
        finally:
            try:
                connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"),
                    {"lock_id": lock_id},
                ).scalar_one()
                connection.commit()
            except Exception:
                connection.invalidate()
                raise
