from typing import Any


def _boolean_flag(record: dict[str, Any], key: str) -> bool | None:
    value = record.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    # Some TronScan TRX/TRC10 endpoints serialize boolean flags as 0/1.
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise ValueError(f"TronScan returned an invalid {key} flag")


def is_confirmed_successful(record: dict[str, Any]) -> bool:
    """Return whether a TronScan record is eligible for finalized history.

    The API request asks for confirmed records. These checks are a second guard
    against inconsistent provider responses. Missing fields are tolerated for
    older API variants, but explicit failures and reverted/rejected records are
    never ingested.
    """
    confirmed = _boolean_flag(record, "confirmed")
    reverted = _boolean_flag(record, "revert")
    rejected = _boolean_flag(record, "rejected")

    if confirmed is False:
        return False
    if reverted is True or rejected is True:
        return False

    for key in ("contractRet", "contract_ret", "finalResult", "result"):
        value = record.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"TronScan returned an invalid {key} status")
        if value.upper() != "SUCCESS":
            return False

    return True
