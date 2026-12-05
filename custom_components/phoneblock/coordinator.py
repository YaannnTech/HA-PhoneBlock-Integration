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
from .const import CALL_LIMIT, DOMAIN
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
FULL_REFRESH_SECONDS = 900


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
            update_interval=timedelta(seconds=60),
            always_update=False,
        )
        self.client = client
        self._status: _Status | None = None
        self._status_time = 0.0
        self._status_generation = 0
        self._fetched_generation = -1
        self._last_seq: Any = None
        self._last_total: int | None = None
        self._last_data: dict[str, Any] | None = None
        self._has_full_data = False
        self._full_generation = 0
        self._fetched_full_generation = 0
        self._full_time = 0.0
        # Older Home Assistant versions can run direct refreshes concurrently.
        self._refresh_lock = asyncio.Lock()

    def invalidate_status(self) -> None:
        """Request fresh action availability after a successful action."""
        self._status_generation += 1

    def force_full_fetch(self) -> None:
        """Request a full call list on the next refresh."""
        self._full_generation += 1

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the list and only retain data needed by the card."""
        try:
            async with self._refresh_lock:
                newest = await self.client.calls(1)
                newest_rows, newest_total = self._validate_calls(newest)
                newest_seq = newest_rows[0].get("seq") if newest_rows else None
                seq_available = not newest_rows or newest_seq is not None
                full_fetch = (
                    not self._has_full_data
                    or self._fetched_full_generation != self._full_generation
                    # Rows can change without a new call (for example a
                    # rating in the dongle web UI), so refetch regularly.
                    or time.monotonic() - self._full_time >= FULL_REFRESH_SECONDS
                    or not seq_available
                    or newest_total != self._last_total
                    or newest_seq != self._last_seq
                )
                previous_data = self._last_data
                if full_fetch:
                    full_generation = self._full_generation
                    calls = await self.client.calls(CALL_LIMIT)
                    fetched_at = time.time()
                    rows, total = self._validate_calls(calls)
                    seq = rows[0].get("seq") if rows else None
                else:
                    if previous_data is None:
                        raise PhoneBlockError("invalid_response")
                    rows = None
                    total = previous_data["total"]
                    fetched_at = previous_data["fetched_at"]
                refresh_status = (
                    self._status is None
                    or time.monotonic() - self._status_time >= 600
                    or self._fetched_generation != self._status_generation
                )
                if refresh_status:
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
                if not full_fetch and not refresh_status:
                    return previous_data
                if full_fetch:
                    call_rows = [
                        {key: row.get(key) for key in CALL_FIELDS}
                        for row in rows[:CALL_LIMIT]
                    ]
                else:
                    call_rows = [dict(call) for call in previous_data["calls"]]
                if full_fetch or refresh_status:
                    display_numbers = await self.hass.async_add_executor_job(
                        format_numbers,
                        [call["number"] for call in call_rows],
                        self._status["dial_prefix"],
                        self.hass.config.country,
                    )
                    for call, display_number in zip(
                        call_rows, display_numbers, strict=True
                    ):
                        call["display_number"] = display_number
                data = {
                    "total": total,
                    "calls": call_rows,
                    "fetched_at": fetched_at,
                    **self._status,
                }
                self._last_data = data
                if full_fetch:
                    self._last_seq = seq
                    self._last_total = total
                    self._has_full_data = True
                    self._fetched_full_generation = full_generation
                    self._full_time = time.monotonic()
                return data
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

    @staticmethod
    def _validate_calls(
        calls: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], int]:
        """Validate a call list response."""
        rows = calls.get("calls")
        total = calls.get("total")
        if not isinstance(rows, list) or not isinstance(total, int) or total < 0:
            raise PhoneBlockError("invalid_response")
        if any(not isinstance(row, dict) for row in rows):
            raise PhoneBlockError("invalid_response")
        return rows, total
