"""Coordinate polling of the local PhoneBlock API."""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import PhoneBlockClient, PhoneBlockError
from .const import CALL_LIMIT, DOMAIN, STALE_AFTER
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
COUNTER_LIMIT = 200
BLOCKED_ASSESSMENTS = frozenset({"spam", "spam_list", "blacklist", "name_pattern"})
# A problem must last this long across successful status polls before Repairs
# shows it, so a short drop or two quick polls after an action do not count.
ISSUE_DELAY_SECONDS = 120
ERROR_LIMIT = 64


def _section(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _boolean(data: dict[str, Any], key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None


def _integer(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    return value if type(value) is int else None


def _text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if not isinstance(value, str):
        return None
    return value.strip()[:ERROR_LIMIT].strip() or None


def _account_problem(status: dict[str, Any]) -> bool | None:
    phoneblock = status["phoneblock"]
    values = (phoneblock["token_set"], phoneblock["token_ok"])
    if False in values:
        return True
    return False if all(value is True for value in values) else None


def _parse_status(status: dict[str, Any]) -> dict[str, Any]:
    phoneblock = _section(status, "phoneblock")
    phonebook = _section(status, "phonebook")
    sip = _section(status, "sip")
    blocklist = _section(status, "blocklist")
    counters = _section(status, "counters")
    clock = _section(status, "time")
    prefix = status.get("dial_prefix")
    version = status.get("firmware_version")
    epoch = _integer(clock, "epoch_s")
    age = _integer(blocklist, "last_ago_s")
    last_update = None
    if (
        _boolean(clock, "valid") is True
        and epoch is not None
        and age is not None
        and age >= 0
    ):
        try:
            last_update = datetime.fromtimestamp(((epoch - age) // 60) * 60, UTC)
        except (OverflowError, OSError, ValueError):
            pass
    return {
        "token_set": bool(phoneblock.get("token_set")),
        "phonebook_available": bool(phonebook.get("available")),
        "dial_prefix": (
            prefix
            if isinstance(prefix, str)
            and prefix
            and status.get("dial_prefix_set") is not False
            else None
        ),
        "phoneblock": {
            "token_set": _boolean(phoneblock, "token_set"),
            "token_ok": _boolean(phoneblock, "token_ok"),
        },
        "sip": {"registered": _boolean(sip, "registered")},
        "blocklist": {
            "ever_ran": _boolean(blocklist, "ever_ran"),
            "last_ok": _boolean(blocklist, "last_ok"),
            "running": _boolean(blocklist, "running"),
            "last_error": _text(blocklist, "last_error"),
            "community_size": _integer(blocklist, "community_size"),
            "personal_size": _integer(blocklist, "personal_size"),
            "last_update": last_update,
        },
        "session_counters": {
            key: value
            if (value := _integer(counters, key)) is not None and value >= 0
            else None
            for key in ("total", "spam_blocked", "legitimate", "errors")
        },
        "firmware_version": version if isinstance(version, str) else None,
    }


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
        self.store = Store[dict[str, int]](
            hass, 1, f"{DOMAIN}.{entry.entry_id}.counters"
        )
        self.counters: dict[str, int] | None = None
        self.blocklist_store = Store[dict[str, str]](
            hass, 1, f"{DOMAIN}.{entry.entry_id}.blocklist"
        )
        self.last_blocklist_success: datetime | None = None
        self._closed = False
        self.call_summary: dict[str, Any] = {}
        self._status: dict[str, Any] | None = None
        self._entry_id = entry.entry_id
        self._bad_since: dict[str, float | None] = {
            "sip_not_registered": None,
            "account_problem": None,
        }
        self._clock = time.monotonic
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

    async def async_load_counters(self) -> None:
        """Load the counter snapshot before the first refresh."""
        self.counters = await self.store.async_load()
        stored = await self.blocklist_store.async_load()
        value = stored.get("last_success") if isinstance(stored, dict) else None
        try:
            parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
        except ValueError:
            parsed = None
        if parsed is not None and parsed.tzinfo is not None:
            self.last_blocklist_success = parsed.astimezone(UTC)

    async def async_close(self) -> None:
        """Stop counting after any running refresh and flush the counters."""
        await self.async_shutdown()
        async with self._refresh_lock:
            self._closed = True
            if self.counters is not None:
                await self.store.async_save(self.counters)
            if self.last_blocklist_success is not None:
                await self.blocklist_store.async_save(self._blocklist_data())

    def _blocklist_data(self) -> dict[str, str]:
        return {"last_success": self.last_blocklist_success.isoformat()}

    def _track_blocklist(self, status: dict[str, Any]) -> None:
        """Remember the newest observed success and derive the list state."""
        blocklist = status["blocklist"]
        attempt = blocklist["last_update"]
        if (
            blocklist["ever_ran"] is True
            and blocklist["last_ok"] is True
            and blocklist["running"] is not True
            and attempt is not None
            and (
                self.last_blocklist_success is None
                or attempt > self.last_blocklist_success
            )
            and not self._closed
        ):
            self.last_blocklist_success = attempt
            self.blocklist_store.async_delay_save(self._blocklist_data, 30)
        success = self.last_blocklist_success
        stale = None if success is None else dt_util.utcnow() - success > STALE_AFTER
        if blocklist["running"] is True:
            state = "updating"
        elif blocklist["ever_ran"] is True and blocklist["last_ok"] is False:
            state = "error"
        elif stale is None:
            state = None
        else:
            state = "outdated" if stale else "current"
        blocklist["last_success"] = success
        blocklist["stale"] = stale
        blocklist["state"] = state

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
                    calls = await self.client.calls(COUNTER_LIMIT)
                    fetched_at = time.time()
                    rows, total = self._validate_calls(calls)
                    seq = rows[0].get("seq") if rows else None
                else:
                    if previous_data is None:
                        raise PhoneBlockError("invalid_response")
                    rows = None
                    total = previous_data["total"]
                    fetched_at = previous_data["fetched_at"]
                generation = self._status_generation
                status = _parse_status(await self.client.status())
                self._track_blocklist(status)
                previous_status = self._status
                if full_fetch:
                    call_rows = [
                        {key: row.get(key) for key in CALL_FIELDS}
                        for row in rows[:CALL_LIMIT]
                    ]
                else:
                    call_rows = [dict(call) for call in previous_data["calls"]]
                if (
                    full_fetch
                    or previous_status is None
                    or (status["dial_prefix"] != previous_status["dial_prefix"])
                ):
                    display_numbers = await self.hass.async_add_executor_job(
                        format_numbers,
                        [call["number"] for call in call_rows],
                        status["dial_prefix"],
                        self.hass.config.country,
                    )
                    for call, display_number in zip(
                        call_rows, display_numbers, strict=True
                    ):
                        call["display_number"] = display_number
                if full_fetch:
                    self._count_calls(rows)
                    last_call = (
                        {
                            "seq": rows[0].get("seq"),
                            "number": rows[0].get("number"),
                            "display_number": call_rows[0]["display_number"],
                            "display": rows[0].get("display"),
                            "assessment": rows[0].get("assessment"),
                            "blocked": isinstance(rows[0].get("assessment"), str)
                            and rows[0]["assessment"] in BLOCKED_ASSESSMENTS,
                            "epoch_s": rows[0].get("epoch_s"),
                        }
                        if rows
                        else None
                    )
                    self.call_summary = self._summarize_calls(rows)
                else:
                    last_call = previous_data["last_call"]
                    if last_call is not None and call_rows:
                        last_call = {
                            **last_call,
                            "display_number": call_rows[0]["display_number"],
                        }
                data = {
                    "total": total,
                    "calls": call_rows,
                    "fetched_at": fetched_at,
                    "last_call": last_call,
                    "counters": dict(self.counters)
                    if self.counters is not None
                    else None,
                    **status,
                }
                self._status = status
                self._fetched_generation = generation
                self._update_issues(status)
                self._update_firmware(status["firmware_version"])
                if data == previous_data:
                    data = previous_data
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

    def _count_calls(self, rows: list[dict[str, Any]]) -> None:
        valid = {
            seq: row
            for row in reversed(rows)
            if (seq := _integer(row, "seq")) is not None
        }
        if not valid:
            return
        counters = dict(
            self.counters
            or {"last_seq": 0, "all": 0, "blocked": 0, "let_through": 0, "errors": 0}
        )
        seed = self.counters is None
        reset = not seed and max(valid) < counters["last_seq"]
        if reset:
            counters["last_seq"] = 0
        elif not seed and min(valid) > counters["last_seq"] + 1:
            _LOGGER.info("Call sequence gap after %s", counters["last_seq"])
        for seq, row in sorted(valid.items()):
            if seq <= counters["last_seq"] and not seed:
                continue
            assessment = row.get("assessment")
            # The first observed assessment is final for counting, even if rated later.
            if assessment != "test":
                counters["all"] += 1
                if isinstance(assessment, str) and assessment in BLOCKED_ASSESSMENTS:
                    counters["blocked"] += 1
                elif assessment == "error":
                    counters["errors"] += 1
                else:
                    # The web UI's legitimate count includes unknown callers,
                    # as well as other calls it did not block.
                    counters["let_through"] += 1
        counters["last_seq"] = max(valid)
        if counters != self.counters and not self._closed:
            self.counters = counters
            self.store.async_delay_save(lambda: dict(self.counters), 30)

    @staticmethod
    def _summarize_calls(rows: list[dict[str, Any]]) -> dict[str, Any]:
        assessments = {
            "legitimate",
            "suspect",
            "spam",
            "spam_list",
            "blacklist",
            "name_pattern",
            "test",
            "error",
            "unknown",
        }
        counts: dict[str, int] = {}
        seqs = []
        for row in rows:
            assessment = row.get("assessment")
            key = (
                assessment
                if isinstance(assessment, str) and assessment in assessments
                else "unknown"
            )
            counts[key] = counts.get(key, 0) + 1
            if (seq := _integer(row, "seq")) is not None:
                seqs.append(seq)
        return {
            "assessments": counts,
            "newest_seq": max(seqs) if seqs else None,
            "oldest_seq": min(seqs) if seqs else None,
        }

    def _update_issues(self, status: dict[str, Any]) -> None:
        registered = status["sip"]["registered"]
        conditions = {
            "sip_not_registered": None if registered is None else not registered,
            "account_problem": _account_problem(status),
        }
        for key, problem in conditions.items():
            issue_id = f"{key}_{self._entry_id}"
            if problem is True:
                now = self._clock()
                since = self._bad_since[key]
                if since is None:
                    self._bad_since[key] = since = now
                if now - since >= ISSUE_DELAY_SECONDS:
                    ir.async_create_issue(
                        self.hass,
                        DOMAIN,
                        issue_id,
                        is_fixable=False,
                        severity=ir.IssueSeverity.WARNING,
                        translation_key=key,
                        translation_placeholders={"name": self.config_entry.title},
                    )
            else:
                self._bad_since[key] = None
                if problem is False:
                    ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _update_firmware(self, version: str | None) -> None:
        if version is None:
            return
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(registry, self._entry_id):
            if (
                DOMAIN,
                self._entry_id,
            ) in device.identifiers and device.sw_version != version:
                registry.async_update_device(device.id, sw_version=version)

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
