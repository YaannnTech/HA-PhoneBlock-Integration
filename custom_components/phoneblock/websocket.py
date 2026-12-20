"""Websocket API that feeds the bundled calls card."""

from copy import deepcopy
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)

from .api import PhoneBlockError
from .const import DOMAIN
from .contact import add_contact
from .entity import device_id_for_entry


def calls_signal(entry_id: str) -> str:
    """Return the dispatcher signal for call list changes of one entry."""
    return f"{DOMAIN}_calls_{entry_id}"


@callback
def async_notify_calls(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Tell subscribed cards that the call list may have changed."""
    async_dispatcher_send(hass, calls_signal(entry.entry_id))


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the websocket commands once."""
    websocket_api.async_register_command(hass, ws_subscribe_calls)
    websocket_api.async_register_command(hass, ws_phonebooks)
    websocket_api.async_register_command(hass, ws_add_contact)


def _payload(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Build the card data, or an unavailable marker."""
    # Not the entry state: it is not LOADED yet while the entry notifies at
    # the end of its setup, and still LOADED while it unloads.
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is not None and coordinator.closed:
        coordinator = None
    data = coordinator.data if coordinator is not None else None
    if data is None or not coordinator.last_update_success:
        return {
            "available": False,
            "device_id": device_id_for_entry(hass, entry),
        }
    return {
        "available": True,
        "device_id": device_id_for_entry(hass, entry),
        "calls": data["calls"],
        "fetched_at": data["fetched_at"],
        "token_set": data["phoneblock"]["token_set"] is True,
        "phonebook_available": data.get("phonebook_available") is True,
    }


def _resolve_entry(hass: HomeAssistant, device_id: str | None) -> ConfigEntry | None:
    """Find the entry for a device, or prefer the only loaded entry."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if device_id is None:
        loaded = [entry for entry in entries if entry.state is ConfigEntryState.LOADED]
        candidates = loaded if len(loaded) == 1 else entries
        return candidates[0] if len(candidates) == 1 else None
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return None
    return next(
        (entry for entry in entries if entry.entry_id in device.config_entries), None
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/phonebooks", vol.Optional("device_id"): str}
)
@websocket_api.async_response
async def ws_phonebooks(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Fetch phonebooks for the card without polling them."""
    entry = _resolve_entry(hass, msg.get("device_id"))
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        connection.send_error(
            msg["id"], "entry_not_found", "PhoneBlock device not found"
        )
        return
    try:
        result = await entry.runtime_data.client.phonebooks()
    except PhoneBlockError as err:
        connection.send_error(msg["id"], err.code, err.code)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/contact/add",
        vol.Optional("device_id"): str,
        vol.Required("number"): str,
        vol.Required("name"): str,
        vol.Optional("number_type", default="home"): str,
        vol.Optional("vip", default=False): bool,
        vol.Inclusive("phonebook_id", "phonebook"): str,
        vol.Inclusive("phonebook_name", "phonebook"): str,
    }
)
@websocket_api.async_response
async def ws_add_contact(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add a contact and return the dongle error code if it fails."""
    entry = _resolve_entry(hass, msg.get("device_id"))
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        connection.send_error(
            msg["id"], "entry_not_found", "PhoneBlock device not found"
        )
        return
    try:
        await add_contact(
            entry,
            msg["number"],
            msg["name"],
            msg["number_type"],
            msg["vip"],
            msg.get("phonebook_id"),
            msg.get("phonebook_name"),
        )
    except PhoneBlockError as err:
        connection.send_error(msg["id"], err.code, err.code)
        return
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/calls/subscribe",
        vol.Optional("device_id"): str,
    }
)
@callback
def ws_subscribe_calls(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the call list now and after every change."""
    device_id = msg.get("device_id")
    entry = _resolve_entry(hass, device_id)
    if entry is None:
        if device_id is None and len(hass.config_entries.async_entries(DOMAIN)) > 1:
            connection.send_error(
                msg["id"], "device_required", "Choose a PhoneBlock device"
            )
        else:
            connection.send_error(
                msg["id"], websocket_api.ERR_NOT_FOUND, "PhoneBlock device not found"
            )
        return

    sent: list[dict[str, Any]] = []
    invalidated = False

    @callback
    def forward() -> None:
        # The coordinator polls every minute; send only when the card data
        # changed, so most polls send nothing.
        if invalidated:
            return
        payload = _payload(hass, entry)
        if sent and sent[0] == payload:
            return
        sent[:] = [deepcopy(payload)]
        connection.send_message(websocket_api.event_message(msg["id"], payload))

    # The signal is bound to the entry id, so the subscription survives
    # reloads of the entry (a new coordinator sends on the same signal).
    unsubscribe_calls = async_dispatcher_connect(
        hass, calls_signal(entry.entry_id), forward
    )
    unsubscribe_entries = None
    if device_id is None:

        @callback
        def entry_changed(change: ConfigEntryChange, changed: ConfigEntry) -> None:
            """Invalidate an implicit selection when it no longer resolves."""
            nonlocal invalidated
            if invalidated or changed.domain != DOMAIN:
                return
            # State transitions of this entry are normal during its reload.
            if (
                changed.entry_id == entry.entry_id
                and change != ConfigEntryChange.REMOVED
            ):
                return
            if _resolve_entry(hass, None) is entry:
                return
            invalidated = True
            connection.send_message(
                websocket_api.event_message(msg["id"], {"error": "device_required"})
            )

        unsubscribe_entries = async_dispatcher_connect(
            hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed
        )

    @callback
    def unsubscribe() -> None:
        """Remove all listeners for this subscription."""
        unsubscribe_calls()
        if unsubscribe_entries is not None:
            unsubscribe_entries()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    forward()
