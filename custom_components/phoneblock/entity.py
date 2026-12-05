"""Shared PhoneBlock entity properties."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PhoneBlockCoordinator


class PhoneBlockEntity(CoordinatorEntity[PhoneBlockCoordinator]):
    """Associate an entity with its PhoneBlock device."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry, key: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="PhoneBlock",
            sw_version=coordinator.data["firmware_version"],
        )
