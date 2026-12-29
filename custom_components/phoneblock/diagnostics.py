"""Privacy-conscious diagnostics for PhoneBlock."""

from datetime import datetime
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api import PhoneBlockError
from .const import ERROR_CODES

REDACT_KEYS = {
    "ip_address",
    "reset_nonce",
    "host",
    "user",
    "auth_user",
    "realm",
    "outbound",
    "stun",
    "public_ip",
    "url",
    "base_url",
    "from",
    "to",
    "internal_number",
    "id",
    "name",
    "patterns",
    "dial_prefix",
    "number",
    "display",
    "label",
    "location",
    "last_error",
    "sync_error",
    "firmware_failed",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted status and aggregate call information."""
    coordinator = entry.runtime_data
    try:
        raw_status = async_redact_data(await coordinator.client.status(), REDACT_KEYS)
    except PhoneBlockError as err:
        raw_status = {"error": err.code if err.code in ERROR_CODES else "unknown_error"}
    return {
        "entry": async_redact_data(dict(entry.data), REDACT_KEYS),
        "last_update_success": coordinator.last_update_success,
        "status": async_redact_data(coordinator.status, REDACT_KEYS),
        "blocklist": async_redact_data(
            {
                key: (value.isoformat() if isinstance(value, datetime) else value)
                for key, value in coordinator.status["blocklist"].items()
            },
            REDACT_KEYS,
        )
        if coordinator.status
        else None,
        "counters": coordinator.counters,
        "calls": coordinator.call_summary,
        "raw_status": raw_status,
    }
