"""Constants for the PhoneBlock integration."""

from datetime import timedelta

DOMAIN = "phoneblock"
CONF_KIND = "kind"
CONF_SLUG = "slug"
KIND_APP = "app"
KIND_DEVICE = "device"
APP_SUFFIX = "_phoneblock_dongle"
# Most calls sent to the card (its editor
# allows up to 100 rows).
CALL_LIMIT = 100
# Error codes with a translated message.
ERROR_CODES = frozenset(
    {
        "access_protection",
        "app_too_old",
        "cannot_connect",
        "device_forbidden",
        "invalid_response",
        "invalid_number",
        "invalid_rating",
        "is_contact",
        "no_token",
        "rate_failed",
        "invalid",
        "invalid_name",
        "invalid_type",
        "no_fritzbox",
        "no_phonebook",
        "not_writable",
        "phonebook_moved",
        "tr064",
        "oom",
    }
)
# Daily sync plus a margin.
STALE_AFTER = timedelta(hours=26)
