from typing import Any


def is_confirmed_successful(record: dict[str, Any]) -> bool:
    """Return whether a TronScan record is eligible for finalized history.

    The API request already asks TronScan for confirmed records. These checks
    are a second guard against inconsistent or stale provider responses.
    Missing status fields are tolerated for older response variants.
    """
    for key in ("confirmed", "revert", "rejected"):
        value = record.get(key)
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"TronScan returned an invalid {key} flag")

    if record.get("confirmed") is False:
        return False
    if record.get("revert") is True or record.get("rejected") is True:
        return False

    for key in ("contractRet", "finalResult", "result"):
        value = record.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"TronScan returned an invalid {key} status")
        if value.upper() != "SUCCESS":
            return False

    return True
