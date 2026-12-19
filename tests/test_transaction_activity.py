from app.transaction_activity import describe_transaction


def test_describes_common_transfer_and_contract_types() -> None:
    transfer = describe_transaction({"contractType": 1})
    contract_call = describe_transaction(
        {
            "contractType": 31,
            "contractData": {"contract_address": "TContractAddress"},
            "trigger_info": {"methodName": "transfer(address,uint256)"},
            "contractRet": "SUCCESS",
            "confirmed": True,
            "revert": False,
        }
    )

    assert transfer["contract_type"] == 1
    assert transfer["contract_type_name"] == "TransferContract"
    assert transfer["activity_category"] == "transfer"

    assert contract_call == {
        "contract_type": 31,
        "contract_type_name": "TriggerSmartContract",
        "activity_category": "contract",
        "contract_address": "TContractAddress",
        "method_name": "transfer(address,uint256)",
        "execution_status": "SUCCESS",
        "is_confirmed": True,
        "is_reverted": False,
        "operation_details": None,
        "operation_summary": None,
        "parameter_source": None,
    }


def test_describes_staking_governance_and_permission_operations() -> None:
    staking = describe_transaction({"contractType": 57})
    governance = describe_transaction({"contractType": 4})
    permissions = describe_transaction({"contractType": "46"})

    assert staking["contract_type_name"] == "DelegateResourceContract"
    assert staking["activity_category"] == "staking"
    assert governance["activity_category"] == "governance"
    assert permissions["contract_type"] == 46
    assert permissions["activity_category"] == "permissions"


def test_preserves_unknown_and_malformed_contract_types() -> None:
    unknown = describe_transaction({"contractType": 999})
    malformed = describe_transaction(
        {
            "contractType": True,
            "contractData": [],
            "trigger_info": "not-an-object",
            "confirmed": "true",
            "revert": 0,
        }
    )

    assert unknown["contract_type_name"] == "UnknownContractType(999)"
    assert unknown["activity_category"] == "unknown"
    assert malformed == {
        "contract_type": None,
        "contract_type_name": None,
        "activity_category": "unknown",
        "contract_address": None,
        "method_name": None,
        "execution_status": None,
        "is_confirmed": None,
        "is_reverted": None,
        "operation_details": None,
        "operation_summary": None,
        "parameter_source": None,
    }


def test_decodes_stake_2_delegate_resource_from_fullnode_payload() -> None:
    result = describe_transaction(
        {
            "contractType": 57,
            "contract": [
                {
                    "type": "DelegateResourceContract",
                    "parameter": {
                        "value": {
                            "owner_address": "Towner",
                            "receiver_address": "Treceiver",
                            "balance": 2500000,
                            "resource": 1,
                            "lock": True,
                            "lock_period": 86400,
                        }
                    },
                }
            ],
        }
    )

    assert result["contract_type_name"] == "DelegateResourceContract"
    assert result["activity_category"] == "staking"
    assert result["parameter_source"] == "transaction_list"
    assert result["operation_details"] == {
        "owner_address": "Towner",
        "receiver_address": "Treceiver",
        "resource": "ENERGY",
        "amount_raw": "2500000",
        "amount_unit": "SUN",
        "amount_field": "balance",
        "lock": True,
        "lock_period_blocks": 86400,
    }
    assert result["operation_summary"] == (
        "Делегирование 2500000 SUN (ENERGY) → Treceiver, срок 86400 блоков"
    )


def test_decodes_vote_witness_contract_and_vote_targets() -> None:
    result = describe_transaction(
        {
            "contractType": 4,
            "contractData": {
                "owner_address": "Towner",
                "votes": [
                    {"vote_address": "TWitness1", "vote_count": 3},
                    {"vote_address": "TWitness2", "vote_count": 7},
                ],
            },
        }
    )

    assert result["activity_category"] == "governance"
    assert result["parameter_source"] == "transaction_list"
    assert result["operation_details"] == {
        "owner_address": "Towner",
        "votes": [
            {"address": "TWitness1", "count": 3},
            {"address": "TWitness2", "count": 7},
        ],
        "vote_count": 10,
    }
    assert result["operation_summary"] == "Голосование: 10 голосов"


def test_decodes_freeze_balance_v1_from_cached_transaction_details() -> None:
    result = describe_transaction(
        {"contractType": 11},
        {
            "raw_data": {
                "contract": [
                    {
                        "type": "FreezeBalanceContract",
                        "parameter": {
                            "value": {
                                "owner_address": "Towner",
                                "frozen_balance": 7500000,
                                "frozen_duration": 3,
                                "resource": 0,
                            }
                        },
                    }
                ]
            }
        },
    )

    assert result["parameter_source"] == "transaction_details"
    assert result["operation_details"] == {
        "owner_address": "Towner",
        "resource": "BANDWIDTH",
        "amount_raw": "7500000",
        "amount_unit": "SUN",
        "amount_field": "frozen_balance",
        "duration_days": 3,
    }
    assert result["operation_summary"] == "Заморозка 7500000 SUN, ресурс BANDWIDTH, 3 дн."


def test_decodes_permission_update_without_exposing_raw_keys() -> None:
    result = describe_transaction(
        {
            "contractType": 46,
            "contractData": {
                "owner_address": "Towner",
                "owner_permission": {
                    "id": 0,
                    "type": "Owner",
                    "permission_name": "owner",
                    "threshold": 2,
                    "keys": [
                        {"address": "Tkey1", "weight": 1},
                        {"address": "Tkey2", "weight": 1},
                    ],
                },
                "active_permission": [
                    {
                        "id": 2,
                        "type": "Active",
                        "threshold": 1,
                        "keys": [{"address": "Tkey3", "weight": 1}],
                    }
                ],
            },
        }
    )

    assert result["operation_details"] == {
        "owner_address": "Towner",
        "owner_permission": {
            "key_count": 2,
            "id": 0,
            "threshold": 2,
            "type": "Owner",
            "name": "owner",
        },
        "active_permissions": [{"key_count": 1, "id": 2, "threshold": 1, "type": "Active"}],
    }
    assert result["operation_summary"] == "Изменение разрешений аккаунта"
    assert "Tkey1" not in str(result["operation_details"])


def test_unknown_contract_type_remains_visible_without_decoded_parameters() -> None:
    result = describe_transaction(
        {
            "contractType": 999,
            "contract": [
                {
                    "type": "FutureContract",
                    "parameter": {"value": {"some_future_field": "preserve raw only"}},
                }
            ],
        }
    )

    assert result["contract_type_name"] == "FutureContract"
    assert result["activity_category"] == "unknown"
    assert result["operation_details"] is None
    assert result["operation_summary"] is None


def test_decodes_governance_proposal_approval_and_revocation() -> None:
    approved = describe_transaction(
        {
            "contractType": 17,
            "contractData": {
                "proposal_id": 12,
                "is_add_approval": True,
            },
        }
    )
    revoked = describe_transaction(
        {
            "contractType": 17,
            "contractData": {
                "proposal_id": 12,
                "is_add_approval": False,
            },
        }
    )
    unspecified = describe_transaction(
        {
            "contractType": 17,
            "contractData": {"proposal_id": 12},
        }
    )

    assert approved["operation_summary"] == "Подтверждение proposal 12"
    assert revoked["operation_summary"] == "Отзыв подтверждения proposal 12"
    assert unspecified["operation_summary"] == "Изменение подтверждения proposal 12"


def test_decodes_trx_and_trc10_transfer_parameters() -> None:
    trx = describe_transaction(
        {
            "contractType": 1,
            "contractData": {
                "owner_address": "Towner",
                "to_address": "Treceiver",
                "amount": 1_500_000,
            },
        }
    )
    trc10 = describe_transaction(
        {
            "contractType": 2,
            "contractData": {
                "owner_address": "Towner",
                "to_address": "Treceiver",
                "asset_name": "1002000",
                "amount": 2500,
            },
        }
    )

    assert trx["operation_details"] == {
        "owner_address": "Towner",
        "receiver_address": "Treceiver",
        "amount_raw": "1500000",
        "amount_unit": "SUN",
        "amount_field": "amount",
    }
    assert trx["operation_summary"] == "Перевод 1500000 SUN → Treceiver"
    assert trc10["operation_details"] == {
        "owner_address": "Towner",
        "receiver_address": "Treceiver",
        "amount_raw": "2500",
        "amount_unit": "raw_token_units",
        "amount_field": "amount",
        "token_id": "1002000",
    }
    assert trc10["operation_summary"] == (
        "Перевод 2500 единиц TRC10 (token ID 1002000) → Treceiver"
    )
