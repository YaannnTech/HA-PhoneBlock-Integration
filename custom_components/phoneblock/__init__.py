"""PhoneBlock integration setup and services."""

import hashlib
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import PhoneBlockClient, PhoneBlockError
from .const import CONF_KIND, CONF_SLUG, DOMAIN, KIND_APP
from .coordinator import PhoneBlockCoordinator
from .supervisor import app_url

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CARD_PATH = Path(__file__).parent / "frontend" / "phoneblock-calls-card.js"
ERROR_CODES = {
    "access_protection",
    "app_too_old",
    "cannot_connect",
    "device_forbidden",
    "invalid_response",
    "invalid_number",
    "invalid_rating",
    "is_contact",
    "no_token",
    "rate_failed",
}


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

    async def handle_action(call: ServiceCall) -> None:
        """Rate a number on one configured dongle."""
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        entry_id = call.data.get("config_entry_id")
        if entry_id is None:
            if len(entries) != 1:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="entry_required"
                )
            entry_id = entries[0].entry_id
        entry = next((entry for entry in entries if entry.entry_id == entry_id), None)
        if entry is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_found"
            )
        coordinator = entry.runtime_data
        try:
            await coordinator.client.rate(
                call.data["number"], spam=call.service == "report_spam"
            )
        except PhoneBlockError as err:
            key = err.code if err.code in ERROR_CODES else "unknown"
            error = (
                ServiceValidationError
                if key in {"invalid_number", "invalid_rating", "is_contact", "no_token"}
                else HomeAssistantError
            )
            raise error(translation_domain=DOMAIN, translation_key=key) from err
        coordinator.invalidate_status()
        coordinator.force_full_fetch()
        await coordinator.async_refresh()

    schema = vol.Schema(
        {
            vol.Optional("config_entry_id"): cv.string,
            vol.Required("number"): cv.string,
        }
    )
    for service in ("report_spam", "mark_not_spam"):
        hass.services.async_register(DOMAIN, service, handle_action, schema=schema)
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
            "app_too_old",
            "device_forbidden",
        }:
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN, translation_key=cause.translation_key
            ) from err
        raise
    entry.runtime_data = coordinator
    registry = er.async_get(hass)
    old_entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_blocklist_update"
    )
    if old_entity_id is not None:
        registry.async_remove(old_entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_options))
    return True


async def _async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entities and release the coordinator."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_close()
    _delete_issues(hass, entry)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove stored counters and issues belonging to the deleted entry."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.counters").async_remove()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.blocklist").async_remove()
    _delete_issues(hass, entry)


def _delete_issues(hass: HomeAssistant, entry: ConfigEntry) -> None:
    for key in ("sip_not_registered", "account_problem"):
        ir.async_delete_issue(hass, DOMAIN, f"{key}_{entry.entry_id}")
