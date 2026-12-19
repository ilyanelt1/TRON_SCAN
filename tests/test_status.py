import pytest
from app.status import is_confirmed_successful


@pytest.mark.parametrize(
    "record",
    [
        {"confirmed": True, "contractRet": "SUCCESS"},
        {"confirmed": 1, "contract_ret": "SUCCESS", "revert": 0},
        {"finalResult": "SUCCESS"},
        {},
    ],
)
def test_accepts_confirmed_or_legacy_success_records(record: dict[str, object]) -> None:
    assert is_confirmed_successful(record) is True


@pytest.mark.parametrize(
    "record",
    [
        {"confirmed": False},
        {"confirmed": 0},
        {"revert": True},
        {"revert": 1},
        {"rejected": True},
        {"contractRet": "REVERT"},
        {"contract_ret": "FAIL"},
        {"finalResult": "FAIL"},
        {"result": "REVERT"},
    ],
)
def test_rejects_unconfirmed_reverted_or_failed_records(
    record: dict[str, object],
) -> None:
    assert is_confirmed_successful(record) is False


def test_rejects_invalid_numeric_confirmation_flag() -> None:
    with pytest.raises(ValueError, match="invalid confirmed"):
        is_confirmed_successful({"confirmed": 2})
