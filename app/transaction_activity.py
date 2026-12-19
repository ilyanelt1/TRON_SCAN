"""Decode top-level TRON transaction contract types without guessing unknown values."""

from collections.abc import Mapping
from typing import Any

CONTRACT_TYPES: dict[int, tuple[str, str]] = {
    0: ("AccountCreateContract", "account"),
    1: ("TransferContract", "transfer"),
    2: ("TransferAssetContract", "transfer"),
    3: ("VoteAssetContract", "deprecated"),
    4: ("VoteWitnessContract", "governance"),
    5: ("WitnessCreateContract", "governance"),
    6: ("AssetIssueContract", "token"),
    8: ("WitnessUpdateContract", "governance"),
    9: ("ParticipateAssetIssueContract", "token"),
    10: ("AccountUpdateContract", "account"),
    11: ("FreezeBalanceContract", "staking"),
    12: ("UnfreezeBalanceContract", "staking"),
    13: ("WithdrawBalanceContract", "rewards"),
    14: ("UnfreezeAssetContract", "token"),
    15: ("UpdateAssetContract", "token"),
    16: ("ProposalCreateContract", "governance"),
    17: ("ProposalApproveContract", "governance"),
    18: ("ProposalDeleteContract", "governance"),
    19: ("SetAccountIdContract", "account"),
    20: ("CustomContract", "deprecated"),
    30: ("CreateSmartContract", "contract"),
    31: ("TriggerSmartContract", "contract"),
    32: ("GetContract", "contract_query"),
    33: ("UpdateSettingContract", "contract_management"),
    41: ("ExchangeCreateContract", "exchange"),
    42: ("ExchangeInjectContract", "exchange"),
    43: ("ExchangeWithdrawContract", "exchange"),
    44: ("ExchangeTransactionContract", "exchange"),
    45: ("UpdateEnergyLimitContract", "contract_management"),
    46: ("AccountPermissionUpdateContract", "permissions"),
    48: ("ClearABIContract", "contract_management"),
    49: ("UpdateBrokerageContract", "governance"),
    52: ("MarketSellAssetContract", "market"),
    53: ("MarketCancelOrderContract", "market"),
    54: ("FreezeBalanceV2Contract", "staking"),
    55: ("UnfreezeBalanceV2Contract", "staking"),
    56: ("WithdrawExpireUnfreezeContract", "staking"),
    57: ("DelegateResourceContract", "staking"),
    58: ("UnDelegateResourceContract", "staking"),
    59: ("CancelAllUnfreezeV2Contract", "staking"),
}


def _mapping(value: object) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


def _optional_text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _contract_type(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        normalized = value.strip()
        if normalized.isdigit():
            return int(normalized)
    return None


def describe_transaction(raw_data: Mapping[str, Any]) -> dict[str, object]:
    """Return user-facing metadata from a TronScan transaction-list record.

    Unknown and malformed contract type values remain visible as unclassified
    activity; they are never silently dropped or treated as transfers.
    """
    contract_type = _contract_type(raw_data.get("contractType"))
    definition = CONTRACT_TYPES.get(contract_type) if contract_type is not None else None
    if definition is None:
        contract_type_name = (
            f"UnknownContractType({contract_type})" if contract_type is not None else None
        )
        activity_category = "unknown"
    else:
        contract_type_name, activity_category = definition

    contract_data = _mapping(raw_data.get("contractData"))
    trigger_info = _mapping(raw_data.get("trigger_info"))
    contract_address = (
        _optional_text(contract_data.get("contract_address"))
        or _optional_text(trigger_info.get("contract_address"))
    )
    method_name = (
        _optional_text(trigger_info.get("methodName"))
        or _optional_text(trigger_info.get("method_name"))
    )
    execution_status = (
        _optional_text(raw_data.get("contractRet"))
        or _optional_text(raw_data.get("result"))
    )
    confirmed_value = raw_data.get("confirmed")
    reverted_value = raw_data.get("revert")

    return {
        "contract_type": contract_type,
        "contract_type_name": contract_type_name,
        "activity_category": activity_category,
        "contract_address": contract_address,
        "method_name": method_name,
        "execution_status": execution_status,
        "is_confirmed": confirmed_value if isinstance(confirmed_value, bool) else None,
        "is_reverted": reverted_value if isinstance(reverted_value, bool) else None,
    }
