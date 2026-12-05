"""Resolve the PhoneBlock app through Home Assistant's Supervisor."""

from aiohasupervisor.exceptions import SupervisorError
from homeassistant.components.hassio import get_supervisor_client, get_supervisor_info
from homeassistant.core import HomeAssistant

from .api import PhoneBlockError
from .const import APP_SUFFIX


def find_app(hass: HomeAssistant) -> str:
    """Find an installed PhoneBlock app in Supervisor information."""
    info = get_supervisor_info(hass)
    if info is None:
        raise PhoneBlockError("cannot_connect")
    slugs = [
        addon["slug"]
        for addon in info.get("addons", [])
        if isinstance(addon.get("slug"), str) and addon["slug"].endswith(APP_SUFFIX)
    ]
    if not slugs:
        raise PhoneBlockError("app_not_found")
    if len(slugs) != 1:
        raise PhoneBlockError("multiple_apps")
    return slugs[0]


async def app_url(hass: HomeAssistant, slug: str) -> str:
    """Read the current Ingress port from Supervisor, not the config entry."""
    try:
        info = await get_supervisor_client(hass).addons.addon_info(slug)
    except SupervisorError as err:
        raise PhoneBlockError("cannot_connect") from err
    port = info.ingress_port
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise PhoneBlockError("cannot_connect")
    return f"http://127.0.0.1:{port}"
