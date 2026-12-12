import hashlib

from fastapi import HTTPException


BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def is_valid_tron_address(address: str) -> bool:
    if not address or any(character not in BASE58_ALPHABET for character in address):
        return False

    decoded_value = 0
    for character in address:
        decoded_value = decoded_value * 58 + BASE58_ALPHABET.index(character)

    payload = decoded_value.to_bytes((decoded_value.bit_length() + 7) // 8, "big")
    leading_zeroes = len(address) - len(address.lstrip("1"))
    decoded = b"\x00" * leading_zeroes + payload
    if len(decoded) != 25:
        return False

    body, checksum = decoded[:-4], decoded[-4:]
    if len(body) != 21 or body[0] != 0x41:
        return False

    expected_checksum = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
    return checksum == expected_checksum


def validate_tron_address(address: str) -> str:
    if not is_valid_tron_address(address):
        raise HTTPException(
            status_code=422,
            detail="address must be a valid Base58Check TRON mainnet address",
        )
    return address
