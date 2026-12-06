"""PhoneBlock call and status sensors."""

from datetime import UTC, datetime
from typing import ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PhoneBlockCoordinator
from .entity import PhoneBlockEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the call and status sensors."""
    async_add_entities(
        [
            CallsSensor(entry.runtime_data, entry),
            LastCallSensor(entry.runtime_data, entry),
            BlocklistStatusSensor(entry.runtime_data, entry),
        ]
        + [
            StatusSensor(entry.runtime_data, entry, key, section, field)
            for key, section, field in (
                ("total_calls", "counters", "all"),
                ("spam_blocked", "counters", "blocked"),
                ("legitimate_calls", "counters", "let_through"),
                ("call_errors", "counters", "errors"),
                ("total_calls_session", "session_counters", "total"),
                ("spam_blocked_session", "session_counters", "spam_blocked"),
                ("legitimate_calls_session", "session_counters", "legitimate"),
                ("call_errors_session", "session_counters", "errors"),
                ("community_blocklist_size", "blocklist", "community_size"),
                ("personal_blocklist_size", "blocklist", "personal_size"),
                ("last_blocklist_check", "blocklist", "last_update"),
                ("last_successful_blocklist_update", "blocklist", "last_success"),
            )
        ]
    )


class CallsSensor(PhoneBlockEntity, SensorEntity):
    """Expose the count and a bounded list of recent calls."""

    _unrecorded_attributes = frozenset({"calls"})

    def __init__(self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry) -> None:
        """Initialize the call sensor."""
        super().__init__(coordinator, entry, "calls")
        self._entry_id = entry.entry_id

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
        super().__init__(coordinator, entry, key)
        self._section = section
        self._field = field
        if section == "counters":
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            if key in ("last_blocklist_check", "last_successful_blocklist_update"):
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
        super().__init__(coordinator, entry, "last_call")
        self._entry_id = entry.entry_id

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
            "config_entry_id": self._entry_id,
        }


class BlocklistStatusSensor(PhoneBlockEntity, SensorEntity):
    """Summarize how current the blocklist is."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = ["current", "outdated", "error", "updating"]

    def __init__(self, coordinator: PhoneBlockCoordinator, entry: ConfigEntry) -> None:
        """Initialize the blocklist status sensor."""
        super().__init__(coordinator, entry, "blocklist_status")

    @property
    def native_value(self) -> str | None:
        """Return the derived blocklist state."""
        return self.coordinator.data["blocklist"]["state"]

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the error text and the known times."""
        blocklist = self.coordinator.data["blocklist"]
        return {
            "last_error": blocklist["last_error"],
            "last_successful_update": _iso(blocklist["last_success"]),
            "last_attempt": _iso(blocklist["last_update"]),
        }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
