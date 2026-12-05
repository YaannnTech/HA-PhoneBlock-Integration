"""Coordinate polling of the local PhoneBlock API."""

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import PhoneBlockClient, PhoneBlockError
from .const import DOMAIN, MAX_CALLS

CALL_FIELDS = ("epoch_s", "age_s", "number", "display", "assessment")
_LOGGER = logging.getLogger(__name__)


class PhoneBlockCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the call list and action availability."""

    def __init__(self, hass: HomeAssistant, client: PhoneBlockClient) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, logger=_LOGGER, name=DOMAIN, update_interval=timedelta(seconds=30)
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the list and only retain data needed by the card."""
        try:
            calls = await self.client.calls()
            status = await self.client.status()
            rows = calls.get("calls")
            total = calls.get("total")
            if not isinstance(rows, list) or not isinstance(total, int) or total < 0:
                raise PhoneBlockError("invalid_response")
            if any(not isinstance(row, dict) for row in rows):
                raise PhoneBlockError("invalid_response")
            return {
                "total": total,
                "calls": [
                    {key: row.get(key) for key in CALL_FIELDS}
                    for row in rows[:MAX_CALLS]
                ],
                "token_set": bool(status.get("phoneblock", {}).get("token_set")),
                "phonebook_available": bool(
                    status.get("phonebook", {}).get("available")
                ),
            }
        except PhoneBlockError as err:
            if err.code == "access_protection":
                raise UpdateFailed(
                    "Turn off access protection in the dongle web UI"
                ) from err
            raise UpdateFailed(f"PhoneBlock: {err}") from err
        except AttributeError as err:
            raise UpdateFailed(f"PhoneBlock: {err}") from err
