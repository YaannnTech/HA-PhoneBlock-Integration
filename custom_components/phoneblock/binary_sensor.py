"""PhoneBlock status binary sensors."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PhoneBlockCoordinator, _account_problem
from .entity import PhoneBlockEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the status binary sensors."""
    async_add_entities(
        [
            StatusBinarySensor(entry.runtime_data, entry, key)
            for key in ("sip_registration", "account", "blocklist_update")
        ]
    )


class StatusBinarySensor(PhoneBlockEntity, BinarySensorEntity):
    """Expose one validated status condition."""

    def __init__(
        self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry, key: str
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, key)
        self._key = key
        if key == "sip_registration":
            self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
        else:
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        """Return the status condition, or unknown for incomplete data."""
        data = self.coordinator.data
        if self._key == "sip_registration":
            return data["sip"]["registered"]
        if self._key == "account":
            return _account_problem(data)
        blocklist = data["blocklist"]
        if blocklist["ever_ran"] is None or blocklist["last_ok"] is None:
            return None
        if blocklist["ever_ran"] and not blocklist["last_ok"]:
            return True
        return blocklist["stale"]
