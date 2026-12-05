"""PhoneBlock integration setup and services."""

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
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import PhoneBlockClient, PhoneBlockError
from .const import CONF_KIND, CONF_SLUG, DOMAIN, KIND_APP, VERSION
from .coordinator import PhoneBlockCoordinator
from .supervisor import app_url

PLATFORMS = [Platform.SENSOR]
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


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the bundled card and services once."""
    hass.data.setdefault(DOMAIN, {})
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/phoneblock/phoneblock-calls-card.js",
                str(Path(__file__).parent / "frontend" / "phoneblock-calls-card.js"),
                True,
            )
        ]
    )
    frontend.add_extra_js_url(hass, f"/phoneblock/phoneblock-calls-card.js?v={VERSION}")

    async def handle_action(call: ServiceCall) -> None:
        """Rate a number on one configured dongle."""
        entries = hass.data[DOMAIN]
        entry_id = call.data.get("config_entry_id")
        if entry_id is None:
            if len(entries) != 1:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="entry_required"
                )
            entry_id = next(iter(entries))
        coordinator = entries.get(entry_id)
        if coordinator is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_found"
            )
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
        await coordinator.async_request_refresh()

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
        PhoneBlockClient(
            async_get_clientsession(hass), url, is_app=entry.data[CONF_KIND] == KIND_APP
        ),
    )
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
    hass.data[DOMAIN][entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entities and release the coordinator."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data[DOMAIN].pop(entry.entry_id)
    return True
