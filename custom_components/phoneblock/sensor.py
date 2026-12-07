"""PhoneBlock call and status sensors."""

from datetime import UTC, datetime
from typing import ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PhoneBlockCoordinator
from .entity import PhoneBlockEntity, device_id_for_entry


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the call and status sensors."""
    async_add_entities(
        [
            LastCallSensor(entry.runtime_data, entry),
            BlocklistUpdateSensor(entry.runtime_data, entry),
        ]
        + [
            StatusSensor(entry.runtime_data, entry, key, section, field)
            for key, section, field in (
                ("calls_all_time", "counters", "all"),
                ("spam_blocked_all_time", "counters", "blocked"),
                ("legitimate_all_time", "counters", "let_through"),
                ("errors_all_time", "counters", "errors"),
                ("calls_session", "session_counters", "total"),
                ("spam_blocked_session", "session_counters", "spam_blocked"),
                ("legitimate_session", "session_counters", "legitimate"),
                ("errors_session", "session_counters", "errors"),
                ("community_blocklist", "blocklist", "community_size"),
                ("personal_blocklist", "blocklist", "personal_size"),
                ("last_blocklist_check", "blocklist", "last_update"),
            )
        ]
    )


class StatusSensor(PhoneBlockEntity, SensorEntity):
    """Expose one validated status value."""

    def __init__(
        self,
        coordinator: PhoneBlockCoordinator,
        entry: ConfigEntry,
        key: str,
        section: str,
        field: str,
    ) -> None:
        """Initialize the status sensor."""
        super().__init__(coordinator, entry, Platform.SENSOR, key)
        self._section = section
        self._field = field
        if section == "counters":
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            if key == "last_blocklist_check":
                self._attr_device_class = SensorDeviceClass.TIMESTAMP
            elif section != "session_counters":
                self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | datetime | None:
        """Return the validated value."""
        section = self.coordinator.data[self._section]
        return section[self._field] if section is not None else None


class LastCallSensor(PhoneBlockEntity, SensorEntity):
    """Expose the newest call for automations."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry) -> None:
        """Initialize the last call sensor."""
        super().__init__(coordinator, entry, Platform.SENSOR, "last_call")
        self._entry = entry

    @property
    def native_value(self) -> datetime | None:
        """Return the newest call time in UTC, if valid."""
        call = self.coordinator.data["last_call"]
        epoch = call["epoch_s"] if call else None
        if type(epoch) is not int or epoch <= 0:
            return None
        try:
            return datetime.fromtimestamp(epoch, UTC)
        except (OverflowError, OSError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the newest call and its unmodified number."""
        call = self.coordinator.data["last_call"]
        return {
            **(
                {key: value for key, value in call.items() if key != "epoch_s"}
                if call
                else {}
            ),
            "device_id": device_id_for_entry(self.hass, self._entry),
        }


class BlocklistUpdateSensor(PhoneBlockEntity, SensorEntity):
    """Summarize how current the blocklist is."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options: ClassVar[list[str]] = ["current", "outdated", "error"]

    def __init__(self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry) -> None:
        """Initialize the blocklist status sensor."""
        super().__init__(coordinator, entry, Platform.SENSOR, "blocklist_update")

    @property
    def native_value(self) -> str | None:
        """Return the derived blocklist state."""
        return self.coordinator.data["blocklist"]["state"]

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the last successful update and any error text."""
        blocklist = self.coordinator.data["blocklist"]
        attributes = {"last_success": _iso(blocklist["last_success"])}
        if blocklist["last_error"] is not None:
            attributes["last_error"] = blocklist["last_error"]
        return attributes


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
