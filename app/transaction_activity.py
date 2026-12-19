"""Decode top-level TRON transaction activity without guessing unknown values."""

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
CONTRACT_CATEGORIES = {name: category for name, category in CONTRACT_TYPES.values()}
RESOURCE_NAMES = {0: "BANDWIDTH", 1: "ENERGY"}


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


def _optional_integer(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        normalized = value.strip()
        if normalized.isdigit():
            return int(normalized)
    return None


def _resource_name(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return RESOURCE_NAMES.get(value, f"UNKNOWN_RESOURCE({value})")
    if isinstance(value, str) and value.strip():
        normalized = value.strip().upper()
        if normalized.isdigit():
            return RESOURCE_NAMES.get(int(normalized), f"UNKNOWN_RESOURCE({normalized})")
        return normalized
    return None


def _contract_rows(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    direct = payload.get("contract")
    nested = _mapping(payload.get("raw_data")).get("contract")
    candidates = direct if isinstance(direct, list) else nested
    if not isinstance(candidates, list):
        return []
    return [_mapping(item) for item in candidates if isinstance(item, Mapping)]


def _parameter_value(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    contracts = _contract_rows(payload)
    if contracts:
        parameter = _mapping(contracts[0].get("parameter"))
        value = _mapping(parameter.get("value"))
        if value:
            return value
    contract_data = _mapping(payload.get("contractData"))
    if contract_data:
        return contract_data
    contract_data = _mapping(payload.get("contract_data"))
    if contract_data:
        return contract_data
    return {}


def _transaction_parameters(
    raw_data: Mapping[str, Any],
    details_data: Mapping[str, Any] | None,
) -> tuple[Mapping[str, Any], str | None]:
    for payload, source in (
        (raw_data, "transaction_list"),
        (details_data, "transaction_details"),
    ):
        if payload is None:
            continue
        value = _parameter_value(payload)
        if value:
            return value, source
    return {}, None


def _permission_summary(value: object) -> dict[str, object] | None:
    permission = _mapping(value)
    if not permission:
        return None
    keys = permission.get("keys")
    key_count = len(keys) if isinstance(keys, list) else 0
    summary: dict[str, object] = {"key_count": key_count}
    permission_id = _optional_integer(permission.get("id"))
    threshold = _optional_integer(permission.get("threshold"))
    permission_type = _optional_text(permission.get("type"))
    permission_name = _optional_text(permission.get("permission_name"))
    if permission_id is not None:
        summary["id"] = permission_id
    if threshold is not None:
        summary["threshold"] = threshold
    if permission_type is not None:
        summary["type"] = permission_type
    if permission_name is not None:
        summary["name"] = permission_name
    return summary


def _decode_permission_changes(parameters: Mapping[str, Any]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key in ("owner_permission", "witness_permission"):
        summary = _permission_summary(parameters.get(key))
        if summary is not None:
            result[key] = summary
    active_permissions = parameters.get("active_permission")
    if isinstance(active_permissions, list):
        summaries = [
            summary
            for item in active_permissions
            if (summary := _permission_summary(item)) is not None
        ]
        if summaries:
            result["active_permissions"] = summaries
    return result


def _decode_votes(value: object) -> list[dict[str, str | int]]:
    if not isinstance(value, list):
        return []
    votes: list[dict[str, str | int]] = []
    for item in value:
        vote = _mapping(item)
        address = _optional_text(vote.get("vote_address"))
        count = _optional_integer(vote.get("vote_count"))
        if address is None or count is None:
            continue
        votes.append({"address": address, "count": count})
    return votes


def _operation_details(
    contract_type_name: str | None,
    parameters: Mapping[str, Any],
) -> dict[str, object] | None:
    if not contract_type_name or not parameters:
        return None

    details: dict[str, object] = {}
    owner = _optional_text(parameters.get("owner_address"))
    receiver = _optional_text(parameters.get("receiver_address"))
    if receiver is None and contract_type_name in {"TransferContract", "TransferAssetContract"}:
        receiver = _optional_text(parameters.get("to_address"))
    resource = _resource_name(parameters.get("resource"))
    proposal_id = _optional_integer(parameters.get("proposal_id"))

    if owner is not None:
        details["owner_address"] = owner
    if receiver is not None:
        details["receiver_address"] = receiver
    if resource is not None:
        details["resource"] = resource
    if proposal_id is not None:
        details["proposal_id"] = proposal_id

    amount_fields = {
        "TransferContract": "amount",
        "TransferAssetContract": "amount",
        "FreezeBalanceContract": "frozen_balance",
        "UnfreezeBalanceV2Contract": "unfreeze_balance",
        "FreezeBalanceV2Contract": "frozen_balance",
        "DelegateResourceContract": "balance",
        "UnDelegateResourceContract": "balance",
    }
    amount_field = amount_fields.get(contract_type_name)
    if amount_field is not None:
        amount = _optional_integer(parameters.get(amount_field))
        if amount is not None:
            details["amount_raw"] = str(amount)
            details["amount_unit"] = (
                "raw_token_units"
                if contract_type_name == "TransferAssetContract"
                else "SUN"
            )
            details["amount_field"] = amount_field

    if contract_type_name == "TransferAssetContract":
        token_id = _optional_text(parameters.get("asset_name"))
        if token_id is not None:
            details["token_id"] = token_id

    if contract_type_name == "FreezeBalanceContract":
        duration = _optional_integer(parameters.get("frozen_duration"))
        if duration is not None:
            details["duration_days"] = duration
    if contract_type_name == "DelegateResourceContract":
        lock = parameters.get("lock")
        if isinstance(lock, bool):
            details["lock"] = lock
        lock_period = _optional_integer(parameters.get("lock_period"))
        if lock_period is not None:
            details["lock_period_blocks"] = lock_period
    if contract_type_name in {"VoteWitnessContract", "VoteAssetContract"}:
        votes = _decode_votes(parameters.get("votes"))
        if votes:
            details["votes"] = votes
            details["vote_count"] = sum(int(vote["count"]) for vote in votes)
    if contract_type_name in {"ProposalApproveContract", "ProposalDeleteContract"}:
        add_approval = parameters.get("is_add_approval")
        if isinstance(add_approval, bool):
            details["is_add_approval"] = add_approval
    if contract_type_name == "ProposalCreateContract":
        proposal_parameters = parameters.get("parameters")
        if isinstance(proposal_parameters, list):
            parameter_count = len(proposal_parameters)
            details["parameter_count"] = parameter_count
            normalized_parameters: list[dict[str, int]] = []
            for item in proposal_parameters:
                entry = _mapping(item)
                key = _optional_integer(entry.get("key"))
                item_value = _optional_integer(entry.get("value"))
                if key is not None and item_value is not None:
                    normalized_parameters.append({"key": key, "value": item_value})
            if normalized_parameters:
                details["parameters"] = normalized_parameters
    if contract_type_name == "AccountPermissionUpdateContract":
        details.update(_decode_permission_changes(parameters))

    return details or None


def _operation_summary(
    contract_type_name: str | None,
    details: Mapping[str, Any] | None,
) -> str | None:
    if not contract_type_name:
        return None
    values = details or {}
    resource = _optional_text(values.get("resource"))
    amount = _optional_text(values.get("amount_raw"))
    receiver = _optional_text(values.get("receiver_address"))
    proposal_id = _optional_integer(values.get("proposal_id"))

    if contract_type_name == "TransferContract":
        summary = f"Перевод {amount} SUN" if amount is not None else "Перевод TRX"
        if receiver:
            summary += f" → {receiver}"
        return summary
    if contract_type_name == "TransferAssetContract":
        token_id = _optional_text(values.get("token_id"))
        summary = f"Перевод {amount} единиц TRC10" if amount is not None else "Перевод TRC10"
        if token_id:
            summary += f" (token ID {token_id})"
        if receiver:
            summary += f" → {receiver}"
        return summary
    if contract_type_name in {"FreezeBalanceContract", "FreezeBalanceV2Contract"}:
        duration = _optional_integer(values.get("duration_days"))
        summary = f"Заморозка {amount} SUN" if amount is not None else "Заморозка TRX"
        if resource:
            summary += f", ресурс {resource}"
        if duration is not None:
            summary += f", {duration} дн."
        return summary
    if contract_type_name in {"UnfreezeBalanceContract", "UnfreezeBalanceV2Contract"}:
        summary = "Разморозка TRX"
        if amount is not None:
            summary += f": {amount} SUN"
        if resource:
            summary += f", ресурс {resource}"
        return summary
    if contract_type_name == "DelegateResourceContract":
        summary = f"Делегирование {amount} SUN" if amount else "Делегирование ресурса"
        if resource:
            summary += f" ({resource})"
        if receiver:
            summary += f" → {receiver}"
        lock_period_blocks = _optional_integer(values.get("lock_period_blocks"))
        if values.get("lock") is True and lock_period_blocks is not None:
            summary += f", срок {lock_period_blocks} блоков"
        return summary
    if contract_type_name == "UnDelegateResourceContract":
        summary = f"Отмена делегирования {amount} SUN" if amount else "Отмена делегирования ресурса"
        if resource:
            summary += f" ({resource})"
        if receiver:
            summary += f" от {receiver}"
        return summary
    if contract_type_name == "WithdrawExpireUnfreezeContract":
        return "Получение размороженных средств"
    if contract_type_name == "CancelAllUnfreezeV2Contract":
        return "Отмена заявок на разморозку"
    if contract_type_name in {"VoteWitnessContract", "VoteAssetContract"}:
        count = _optional_integer(values.get("vote_count"))
        return f"Голосование: {count} голосов" if count is not None else "Голосование"
    if contract_type_name == "ProposalCreateContract":
        count = _optional_integer(values.get("parameter_count"))
        if count is not None:
            return f"Создание proposal ({count} параметров)"
        return "Создание proposal"
    if contract_type_name == "ProposalApproveContract":
        is_add_approval = values.get("is_add_approval")
        if is_add_approval is True:
            action = "Подтверждение"
        elif is_add_approval is False:
            action = "Отзыв подтверждения"
        else:
            action = "Изменение подтверждения"
        if proposal_id is not None:
            return f"{action} proposal {proposal_id}"
        return action + " proposal"
    if contract_type_name == "ProposalDeleteContract":
        if proposal_id is not None:
            return f"Удаление proposal {proposal_id}"
        return "Удаление proposal"
    if contract_type_name == "AccountPermissionUpdateContract":
        return "Изменение разрешений аккаунта"
    if contract_type_name == "WithdrawBalanceContract":
        return "Получение наград"
    return None


def describe_transaction(
    raw_data: Mapping[str, Any],
    details_data: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    """Return user-facing metadata from TronScan transaction responses.

    Parameter details are decoded from either the top-level transaction-list
    `contractData` object or FullNode-style `raw_data.contract[0]` payloads.
    Unknown and malformed contract type values remain visible as unclassified
    activity; their raw provider response stays stored but is not exposed here.
    """
    contract_type = _contract_type(raw_data.get("contractType"))
    definition = CONTRACT_TYPES.get(contract_type) if contract_type is not None else None
    contract_type_name: str | None
    contract_rows = _contract_rows(raw_data)
    if not contract_rows and details_data is not None:
        contract_rows = _contract_rows(details_data)
    contract_name_from_payload = (
        _optional_text(contract_rows[0].get("type")) if contract_rows else None
    )

    if definition is None and contract_name_from_payload:
        contract_type_name = contract_name_from_payload
        activity_category = CONTRACT_CATEGORIES.get(contract_type_name, "unknown")
    elif definition is None:
        contract_type_name = (
            f"UnknownContractType({contract_type})" if contract_type is not None else None
        )
        activity_category = "unknown"
    else:
        contract_type_name, activity_category = definition

    contract_data = _mapping(raw_data.get("contractData"))
    trigger_info = _mapping(raw_data.get("trigger_info"))
    if details_data is not None:
        contract_data = contract_data or _mapping(details_data.get("contractData"))
        trigger_info = trigger_info or _mapping(details_data.get("trigger_info"))
    contract_address = _optional_text(contract_data.get("contract_address")) or _optional_text(
        trigger_info.get("contract_address")
    )
    method_name = _optional_text(trigger_info.get("methodName")) or _optional_text(
        trigger_info.get("method_name")
    )
    execution_status = _optional_text(raw_data.get("contractRet")) or _optional_text(
        raw_data.get("result")
    )
    if execution_status is None and details_data is not None:
        execution_status = _optional_text(details_data.get("contractRet")) or _optional_text(
            details_data.get("result")
        )
    confirmed_value = raw_data.get("confirmed")
    reverted_value = raw_data.get("revert")
    if details_data is not None:
        if not isinstance(confirmed_value, bool):
            confirmed_value = details_data.get("confirmed")
        if not isinstance(reverted_value, bool):
            reverted_value = details_data.get("revert")

    parameters, parameter_source = _transaction_parameters(raw_data, details_data)
    operation_details = _operation_details(contract_type_name, parameters)
    if operation_details is None:
        parameter_source = None
    operation_summary = _operation_summary(contract_type_name, operation_details)

    return {
        "contract_type": contract_type,
        "contract_type_name": contract_type_name,
        "activity_category": activity_category,
        "contract_address": contract_address,
        "method_name": method_name,
        "execution_status": execution_status,
        "is_confirmed": confirmed_value if isinstance(confirmed_value, bool) else None,
        "is_reverted": reverted_value if isinstance(reverted_value, bool) else None,
        "operation_details": operation_details,
        "operation_summary": operation_summary,
        "parameter_source": parameter_source,
    }
