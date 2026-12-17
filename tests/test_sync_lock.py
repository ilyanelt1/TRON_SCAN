from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app.sync_lock import SyncAlreadyRunning, wallet_sync_lock


class FakeResult:
    def __init__(self, value: bool) -> None:
        self.value = value

    def scalar_one(self) -> bool:
        return self.value


class FakeConnection:
    def __init__(self, values: list[bool]) -> None:
        self.values = iter(values)
        self.statements: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.invalidated = False

    def execute(self, statement: object, parameters: dict[str, Any]) -> FakeResult:
        self.statements.append((str(statement), parameters))
        return FakeResult(next(self.values))

    def commit(self) -> None:
        self.commits += 1

    def invalidate(self) -> None:
        self.invalidated = True


class FakeConnectionContext:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection = connection

    def __enter__(self) -> FakeConnection:
        return self.connection

    def __exit__(self, *_args: object) -> None:
        return None


class FakeEngine:
    def __init__(self, dialect: str, values: list[bool] | None = None) -> None:
        self.dialect = SimpleNamespace(name=dialect)
        self.connection = FakeConnection(values or [])
        self.connect_calls = 0

    def connect(self) -> FakeConnectionContext:
        self.connect_calls += 1
        return FakeConnectionContext(self.connection)


def test_sqlite_sync_lock_is_a_noop() -> None:
    engine = FakeEngine("sqlite")

    with wallet_sync_lock(engine, "TWalletAddress"):
        pass

    assert engine.connect_calls == 0


def test_postgres_sync_lock_is_acquired_and_released() -> None:
    engine = FakeEngine("postgresql", [True, True])

    with wallet_sync_lock(engine, "TWalletAddress"):
        assert engine.connection.commits == 1

    assert engine.connection.commits == 2
    assert len(engine.connection.statements) == 2
    assert "pg_try_advisory_lock" in engine.connection.statements[0][0]
    assert "pg_advisory_unlock" in engine.connection.statements[1][0]
    assert (
        engine.connection.statements[0][1]["lock_id"]
        == engine.connection.statements[1][1]["lock_id"]
    )


def test_postgres_sync_lock_reports_an_existing_lock() -> None:
    engine = FakeEngine("postgresql", [False])

    with (
        pytest.raises(SyncAlreadyRunning, match="already being synchronized"),
        wallet_sync_lock(engine, "TWalletAddress"),
    ):
        pytest.fail("the protected section must not be entered")

    assert len(engine.connection.statements) == 1
