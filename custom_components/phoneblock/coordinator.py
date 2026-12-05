"""Coordinate polling of the local PhoneBlock API."""

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any, TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import PhoneBlockClient, PhoneBlockError
from .const import CONF_CALL_LIMIT, DEFAULT_CALL_LIMIT, DOMAIN
from .numbers import format_numbers

CALL_FIELDS = (
    "epoch_s",
    "age_s",
    "number",
    "display",
    "assessment",
    "label",
    "wildcard",
    "direct_votes",
    "range_votes",
)
_LOGGER = logging.getLogger(__name__)


class _Status(TypedDict):
    """Cache action availability and the configured country prefix."""

    token_set: bool
    phonebook_available: bool
    dial_prefix: str | None


class PhoneBlockCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the call list and action availability."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: PhoneBlockClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            logger=_LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=30),
        )
        self.client = client
        self._call_limit = entry.options.get(CONF_CALL_LIMIT, DEFAULT_CALL_LIMIT)
        self._status: _Status | None = None
        self._status_time = 0.0
        self._status_generation = 0
        self._fetched_generation = -1
        # Older Home Assistant versions can run direct refreshes concurrently.
        self._refresh_lock = asyncio.Lock()

    def invalidate_status(self) -> None:
        """Request fresh action availability after a successful action."""
        self._status_generation += 1

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the list and only retain data needed by the card."""
        try:
            async with self._refresh_lock:
                calls = await self.client.calls(self._call_limit)
                rows = calls.get("calls")
                total = calls.get("total")
                if (
                    not isinstance(rows, list)
                    or not isinstance(total, int)
                    or total < 0
                ):
                    raise PhoneBlockError("invalid_response")
                if any(not isinstance(row, dict) for row in rows):
                    raise PhoneBlockError("invalid_response")
                if (
                    self._status is None
                    or time.monotonic() - self._status_time >= 600
                    or self._fetched_generation != self._status_generation
                ):
                    generation = self._status_generation
                    status = await self.client.status()
                    prefix = status.get("dial_prefix")
                    self._status = {
                        "token_set": bool(
                            status.get("phoneblock", {}).get("token_set")
                        ),
                        "phonebook_available": bool(
                            status.get("phonebook", {}).get("available")
                        ),
                        "dial_prefix": (
                            prefix
                            if isinstance(prefix, str)
                            and prefix
                            and status.get("dial_prefix_set") is not False
                            else None
                        ),
                    }
                    self._status_time = time.monotonic()
                    self._fetched_generation = generation
                calls = [
                    {key: row.get(key) for key in CALL_FIELDS}
                    for row in rows[: self._call_limit]
                ]
                display_numbers = await self.hass.async_add_executor_job(
                    format_numbers,
                    [call["number"] for call in calls],
                    self._status["dial_prefix"],
                    self.hass.config.country,
                )
                for call, display_number in zip(calls, display_numbers, strict=True):
                    call["display_number"] = display_number
                return {"total": total, "calls": calls, **self._status}
        except PhoneBlockError as err:
            if err.code == "access_protection":
                raise UpdateFailed(
                    "Turn off access protection in the dongle web UI"
                ) from err
            if err.code in {"app_too_old", "device_forbidden"}:
                raise UpdateFailed(
                    translation_domain=DOMAIN, translation_key=err.code
                ) from err
            raise UpdateFailed(f"PhoneBlock: {err}") from err
        except AttributeError as err:
            raise UpdateFailed(f"PhoneBlock: {err}") from err
