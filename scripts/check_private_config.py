from __future__ import annotations

import argparse
import ipaddress
import sys
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values


def validate_private_config(values: Mapping[str, str | None]) -> list[str]:
    bind_address = values.get("API_BIND_ADDRESS") or "127.0.0.1"

    try:
        address = ipaddress.ip_address(bind_address)
    except ValueError:
        return ["API_BIND_ADDRESS must be an IP address (use 127.0.0.1 or a private interface IP)"]

    if address.is_unspecified:
        return ["API_BIND_ADDRESS must not be a wildcard address (0.0.0.0 or ::)"]
    if not address.is_loopback and (
        not address.is_private or address.is_reserved or address.is_link_local or address.is_multicast
    ):
        return ["API_BIND_ADDRESS must be loopback or a private-network IP address"]

    if not address.is_loopback:
        password = values.get("POSTGRES_PASSWORD") or ""
        if password == "tronscan-local-only" or len(password) < 32:
            return [
                "non-loopback API binding requires POSTGRES_PASSWORD with at least 32 characters; "
                "generate one with: openssl rand -hex 32"
            ]

    return []


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate that the Compose API bind and database password are suitable "
        "for a private deployment."
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()

    if not args.env_file.is_file():
        print(f"Configuration file not found: {args.env_file}", file=sys.stderr)
        return 2

    values = dotenv_values(args.env_file)
    errors = validate_private_config(values)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(f"Private deployment configuration accepted: {args.env_file}")
    print("The API bind is loopback/private and PostgreSQL is not published by Compose.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
