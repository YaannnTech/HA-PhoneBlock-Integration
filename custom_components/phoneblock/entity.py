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


def device_id_for_entry(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Return the device registry ID belonging to a PhoneBlock entry."""
    registry = dr.async_get(hass)
    device = registry.async_get_device(
        {(DOMAIN, entry.entry_id)},
        set(),
    )
    if device is None:
        raise RuntimeError(f"Missing PhoneBlock device for {entry.entry_id}")
    return device.id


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
        name = re.sub(
            r"^phoneblock[\s_-]*",
            "",
            entry.title,
            count=1,
            flags=re.IGNORECASE,
        )
        rest = slugify(name)
        self.entity_id = (
            f"{platform}.phoneblock_{rest}_{key}"
            if rest
            else f"{platform}.phoneblock_{key}"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="PhoneBlock",
            sw_version=coordinator.data["firmware_version"],
        )
