"""PhoneBlock call count sensor."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PhoneBlockCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the call count sensor."""
    async_add_entities([CallsSensor(entry.runtime_data, entry)])


class CallsSensor(CoordinatorEntity[PhoneBlockCoordinator], SensorEntity):
    """Expose the count and a bounded list of recent calls."""

    _attr_has_entity_name = True
    _attr_translation_key = "calls"
    _unrecorded_attributes = frozenset({"calls"})

    def __init__(self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry) -> None:
        """Initialize the call sensor."""
        super().__init__(coordinator)
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_calls"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="PhoneBlock",
        )

    @property
    def native_value(self) -> int:
        """Return the number of listed calls."""
        return self.coordinator.data["total"]

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the bounded card data without recording call details."""
        return {
            "calls": self.coordinator.data["calls"],
            "fetched_at": self.coordinator.data["fetched_at"],
            "token_set": self.coordinator.data["token_set"],
            "phonebook_available": self.coordinator.data["phonebook_available"],
            "config_entry_id": self._entry_id,
        }
