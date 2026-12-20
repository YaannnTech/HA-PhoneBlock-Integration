"""PhoneBlock integration setup and services."""

import hashlib
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import (
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import PhoneBlockClient, PhoneBlockError
from .const import CONF_KIND, CONF_SLUG, DOMAIN, ERROR_CODES, KIND_APP
from .contact import add_contact
from .coordinator import PhoneBlockCoordinator
from .entity import default_entity_id
from .supervisor import app_url
from .websocket import async_notify_calls
from .websocket import async_register as async_register_websocket

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CARD_PATH = Path(__file__).parent / "frontend" / "phoneblock-calls-card.js"

_LOGGER = logging.getLogger(__name__)
_SENSOR_KEY_MIGRATIONS = {
    "total_calls": "calls_all_time",
    "spam_blocked": "blocked_all_time",
    "legitimate_calls": "legitimate_all_time",
    "call_errors": "errors_all_time",
    "total_calls_session": "calls_session",
    "legitimate_calls_session": "legitimate_session",
    "call_errors_session": "errors_session",
    "community_blocklist_size": "community_blocklist",
    "personal_blocklist_size": "personal_blocklist",
    "spam_blocked_all_time": "blocked_all_time",
    "spam_blocked_session": "blocked_session",
}
# Keys whose default entity IDs follow the rename. A customized entity ID or
# a taken target stays as it is.
_SENSOR_ENTITY_ID_RENAMES = frozenset(
    {"spam_blocked", "spam_blocked_all_time", "spam_blocked_session"}
)


CARD_URL_KEY = f"{DOMAIN}_card_url"


async def _async_register_card(hass: HomeAssistant) -> None:
    """Load the card under a URL that changes with its content.

    Runs at startup and on every entry setup. Reloading the integration
    changes the URL in newly served pages; open browsers need a page reload.
    """
    card_hash = await hass.async_add_executor_job(
        lambda: hashlib.sha256(CARD_PATH.read_bytes()).hexdigest()
    )
    url = f"/phoneblock/phoneblock-calls-card.js?v={card_hash}"
    previous = hass.data.get(CARD_URL_KEY)
    if previous == url:
        return
    if previous is not None:
        frontend.remove_extra_js_url(hass, previous)
    frontend.add_extra_js_url(hass, url)
    hass.data[CARD_URL_KEY] = url


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the bundled card and services once."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/phoneblock/phoneblock-calls-card.js",
                str(CARD_PATH),
                True,
            )
        ]
    )
    await _async_register_card(hass)
    async_register_websocket(hass)

    async def handle_action(call: ServiceCall) -> None:
        """Apply an action to one configured PhoneBlock device."""
        loaded_entries = hass.config_entries.async_loaded_entries(DOMAIN)
        device_id = call.data.get("device_id")
        if device_id is None:
            if len(loaded_entries) != 1:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="entry_required"
                )
            entry = loaded_entries[0]
        else:
            device = dr.async_get(hass).async_get(device_id)
            entry = next(
                (
                    entry
                    for entry in loaded_entries
                    if device is not None and entry.entry_id in device.config_entries
                ),
                None,
            )
        if entry is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_found"
            )
        coordinator = entry.runtime_data
        try:
            if call.service == "add_contact":
                await add_contact(
                    entry,
                    call.data["number"],
                    call.data["name"],
                    call.data["type"],
                    call.data["vip"],
                    call.data.get("phonebook_id"),
                    lookup_name=True,
                )
            else:
                await coordinator.client.rate(
                    call.data["number"], spam=call.service == "report_spam"
                )
        except PhoneBlockError as err:
            key = err.code if err.code in ERROR_CODES else "unknown"
            error = (
                ServiceValidationError
                if key
                in {
                    "invalid",
                    "invalid_number",
                    "invalid_rating",
                    "is_contact",
                    "no_token",
                    "invalid_name",
                    "invalid_type",
                    "no_fritzbox",
                    "no_phonebook",
                    "not_writable",
                    "phonebook_moved",
                }
                else HomeAssistantError
            )
            raise error(translation_domain=DOMAIN, translation_key=key) from err
        if call.service != "add_contact":
            coordinator.invalidate_status()
            coordinator.force_full_fetch()
            await coordinator.async_refresh()

    schema = vol.Schema(
        {
            vol.Optional("device_id"): cv.string,
            vol.Required("number"): cv.string,
        }
    )
    for service in ("report_spam", "add_to_whitelist"):
        hass.services.async_register(DOMAIN, service, handle_action, schema=schema)
    hass.services.async_register(
        DOMAIN,
        "add_contact",
        handle_action,
        schema=vol.Schema(
            {
                vol.Optional("device_id"): cv.string,
                vol.Required("number"): cv.string,
                vol.Required("name"): cv.string,
                vol.Optional("type", default="home"): vol.In(
                    ("home", "mobile", "work", "fax_home", "fax_work")
                ),
                vol.Optional("vip", default=False): cv.boolean,
                vol.Optional("phonebook_id"): cv.string,
            }
        ),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a device and resolve the app port on every setup."""
    if CARD_URL_KEY in hass.data:
        # Pick up a changed card file on an integration reload.
        await _async_register_card(hass)
    try:
        url = (
            await app_url(hass, entry.data[CONF_SLUG])
            if entry.data[CONF_KIND] == KIND_APP
            else f"http://{entry.data[CONF_HOST]}"
        )
    except PhoneBlockError as err:
        raise ConfigEntryNotReady(f"PhoneBlock: {err.code}") from err
    coordinator = PhoneBlockCoordinator(
        hass,
        entry,
        PhoneBlockClient(
            async_get_clientsession(hass), url, is_app=entry.data[CONF_KIND] == KIND_APP
        ),
    )
    await coordinator.async_load_counters()
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        cause = err.__cause__
        if isinstance(cause, HomeAssistantError) and cause.translation_key in {
            "access_protection",
            "app_too_old",
            "device_forbidden",
        }:
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN, translation_key=cause.translation_key
            ) from err
        raise
    entry.runtime_data = coordinator
    await _async_migrate_sensor_unique_ids(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_options))
    entry.async_on_unload(
        coordinator.async_add_listener(lambda: async_notify_calls(hass, entry))
    )
    async_notify_calls(hass, entry)
    return True


async def _async_migrate_sensor_unique_ids(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Rename legacy sensor keys, and the default entity IDs of renamed ones."""
    registry = er.async_get(hass)

    @callback
    def migrate(entity_entry: er.RegistryEntry) -> dict[str, Any] | None:
        if entity_entry.domain != Platform.SENSOR or entity_entry.platform != DOMAIN:
            return None
        prefix = f"{entry.entry_id}_"
        if not entity_entry.unique_id.startswith(prefix):
            return None
        old_key = entity_entry.unique_id.removeprefix(prefix)
        if (new_key := _SENSOR_KEY_MIGRATIONS.get(old_key)) is None:
            return None
        new_unique_id = f"{prefix}{new_key}"
        if registry.async_get_entity_id(Platform.SENSOR, DOMAIN, new_unique_id):
            _LOGGER.warning(
                "Cannot migrate sensor entity %s to unique ID %s because it "
                "already exists",
                entity_entry.entity_id,
                new_unique_id,
            )
            return None
        changes: dict[str, Any] = {"new_unique_id": new_unique_id}
        new_entity_id = default_entity_id(entry, Platform.SENSOR, new_key)
        if (
            old_key in _SENSOR_ENTITY_ID_RENAMES
            and entity_entry.entity_id
            == default_entity_id(entry, Platform.SENSOR, old_key)
            # A state without a registry entry (for example a YAML sensor)
            # also blocks the ID; renaming onto it would fail the setup.
            and registry.async_get(new_entity_id) is None
            and hass.states.async_available(new_entity_id)
        ):
            changes["new_entity_id"] = new_entity_id
        return changes

    await er.async_migrate_entries(hass, entry.entry_id, migrate)


async def _async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entities and release the coordinator."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_close()
    _delete_issues(hass, entry)
    async_notify_calls(hass, entry)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove stored counters and issues belonging to the deleted entry."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.counters").async_remove()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.blocklist").async_remove()
    _delete_issues(hass, entry)


def _delete_issues(hass: HomeAssistant, entry: ConfigEntry) -> None:
    for key in ("sip_not_registered", "account_problem"):
        ir.async_delete_issue(hass, DOMAIN, f"{key}_{entry.entry_id}")
