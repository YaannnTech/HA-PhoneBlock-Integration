"""Format phone numbers for display without changing action inputs."""

import re
from typing import Any

import phonenumbers


def format_numbers(
    numbers: list[Any], dial_prefix: str | None, fallback_region: str | None
) -> list[str]:
    """Format possible numbers using the dongle prefix or Home Assistant region."""
    region = None
    if dial_prefix and re.fullmatch(r"\+?[0-9]{1,3}", dial_prefix):
        region = phonenumbers.region_code_for_country_code(int(dial_prefix.lstrip("+")))
    if not region or region in {"001", "ZZ"}:
        region = fallback_region

    formatted = []
    for number in numbers:
        raw = number if isinstance(number, str) else ""
        if not re.fullmatch(r"\+?[0-9]+", raw):
            formatted.append(raw)
            continue
        candidate = "+" + raw[2:] if raw.startswith("00") else raw
        try:
            parsed = phonenumbers.parse(candidate, region)
        except phonenumbers.NumberParseException:
            formatted.append(raw)
            continue
        formatted.append(
            phonenumbers.format_number(
                parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL
            )
            if phonenumbers.is_possible_number(parsed)
            else raw
        )
    return formatted
