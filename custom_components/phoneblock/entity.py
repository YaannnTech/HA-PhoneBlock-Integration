"""Shared PhoneBlock entity properties."""

import re

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN
from .coordinator import PhoneBlockCoordinator


def device_id_for_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> str | None:
    """Return the device registry ID, or None before the device exists."""
    registry = dr.async_get(hass)
    identifier = (DOMAIN, entry.entry_id)
    if hasattr(registry, "async_get_device_by_identifier"):
        lookup = registry.async_get_device_by_identifier
        device = lookup(identifier, entry.entry_id)
    else:
        device = registry.async_get_device({identifier}, set())
    return device.id if device is not None else None


def default_entity_id(entry: ConfigEntry, platform: str, key: str) -> str:
    """Return the entity ID the integration picks for a key."""
    name = re.sub(
        r"^phoneblock[\s_-]*",
        "",
        entry.title,
        count=1,
        flags=re.IGNORECASE,
    )
    rest = slugify(name)
    return (
        f"{platform}.phoneblock_{rest}_{key}"
        if rest
        else f"{platform}.phoneblock_{key}"
    )


class PhoneBlockEntity(CoordinatorEntity[PhoneBlockCoordinator]):
    """Associate an entity with its PhoneBlock device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PhoneBlockCoordinator,
        entry: ConfigEntry,
        platform: Platform,
        key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self.entity_id = default_entity_id(entry, platform, key)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="PhoneBlock",
            sw_version=coordinator.data["firmware_version"],
        )
