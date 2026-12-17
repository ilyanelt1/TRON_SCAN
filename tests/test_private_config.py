from __future__ import annotations

import ipaddress
from pathlib import Path

import yaml
from scripts.check_private_config import validate_private_config


def test_default_loopback_binding_allows_local_example_password() -> None:
    assert validate_private_config({"POSTGRES_PASSWORD": "tronscan-local-only"}) == []


def test_missing_bind_address_defaults_to_loopback() -> None:
    assert validate_private_config({}) == []


def test_wildcard_bind_is_rejected_even_with_strong_password() -> None:
    errors = validate_private_config(
        {"API_BIND_ADDRESS": str(ipaddress.IPv4Address(0)), "POSTGRES_PASSWORD": "a" * 64}
    )

    assert errors
    assert "wildcard" in errors[0]


def test_public_bind_address_is_rejected() -> None:
    errors = validate_private_config(
        {"API_BIND_ADDRESS": "8.8.8.8", "POSTGRES_PASSWORD": "a" * 64}
    )

    assert errors
    assert "private-network" in errors[0]


def test_private_interface_requires_a_strong_database_password() -> None:
    errors = validate_private_config(
        {"API_BIND_ADDRESS": "10.10.0.5", "POSTGRES_PASSWORD": "tronscan-local-only"}
    )

    assert errors
    assert "at least 32 characters" in errors[0]


def test_private_interface_accepts_long_generated_password() -> None:
    assert (
        validate_private_config(
            {"API_BIND_ADDRESS": "10.10.0.5", "POSTGRES_PASSWORD": "f" * 64}
        )
        == []
    )


def test_compose_does_not_publish_postgres_and_defaults_to_loopback() -> None:
    compose = yaml.safe_load(Path("compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]

    assert "ports" not in services["db"]
    assert "${API_BIND_ADDRESS:-127.0.0.1}" in services["api"]["ports"][0]
