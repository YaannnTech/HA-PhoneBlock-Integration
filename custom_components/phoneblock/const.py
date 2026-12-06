"""Constants for the PhoneBlock integration."""

from datetime import timedelta

DOMAIN = "phoneblock"
CONF_KIND = "kind"
CONF_SLUG = "slug"
KIND_APP = "app"
KIND_DEVICE = "device"
APP_SUFFIX = "_phoneblock_dongle"
# Max calls requested for the card.
CALL_LIMIT = 100
# PhoneBlock syncs the blocklist daily; the margin covers jitter and a slow run.
STALE_AFTER = timedelta(hours=26)
