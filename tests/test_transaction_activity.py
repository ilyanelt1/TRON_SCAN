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
    }
