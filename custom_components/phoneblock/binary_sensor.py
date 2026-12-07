"""PhoneBlock status binary sensors."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PhoneBlockCoordinator, account_problem
from .entity import PhoneBlockEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the status binary sensors."""
    async_add_entities(
        [
            StatusBinarySensor(entry.runtime_data, entry, key)
            for key in ("sip_registration", "account")
        ]
    )


class StatusBinarySensor(PhoneBlockEntity, BinarySensorEntity):
    """Expose one validated status condition."""

    def __init__(
        self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry, key: str
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, Platform.BINARY_SENSOR, key)
        self._key = key
        self._attr_device_class = BinarySensorDeviceClass.PROBLEM
        if key != "sip_registration":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        """Return the status condition, or unknown for incomplete data."""
        data = self.coordinator.data
        if self._key == "sip_registration":
            registered = data["sip"]["registered"]
            return None if registered is None else not registered
        return account_problem(data)
