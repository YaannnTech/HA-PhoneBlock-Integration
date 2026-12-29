"""Configuration flow for PhoneBlock."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig
from yarl import URL

from .api import PhoneBlockClient, PhoneBlockError
from .const import CONF_KIND, CONF_SLUG, DOMAIN, KIND_APP, KIND_DEVICE
from .supervisor import app_url, find_app

APP_ERRORS = {
    "access_protection",
    "app_not_found",
    "app_too_old",
    "cannot_connect",
    "invalid_response",
    "multiple_apps",
}
DEVICE_ERRORS = {
    "access_protection",
    "cannot_connect",
    "device_forbidden",
    "invalid_response",
}


def normalize_host(host: str) -> str:
    """Accept only a hostname or IP address with an optional port."""
    host = host.strip()
    try:
        url = URL("http://" + host)
        if (
            not url.host
            or url.user is not None
            or url.password is not None
            or url.path not in ("", "/")
            or url.query_string
            or url.fragment
            or any(ch.isspace() for ch in host)
        ):
            raise ValueError
        return url.authority.lower()
    except ValueError as err:
        raise vol.Invalid("Invalid host") from err


class PhoneBlockConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure a PhoneBlock device or Supervisor app."""

    VERSION = 1

    def _default_name(self) -> str:
        """Return the first unused default device name."""
        titles = {
            entry.title for entry in self.hass.config_entries.async_entries(DOMAIN)
        }
        if "PhoneBlock" not in titles:
            return "PhoneBlock"
        suffix = 2
        while f"PhoneBlock {suffix}" in titles:
            suffix += 1
        return f"PhoneBlock {suffix}"

    def _name_schema(self, user_input=None):
        """Build the setup name field with its current suggested value."""
        default = self._default_name()
        return self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(CONF_NAME, default=default): cv.string}),
            user_input or {CONF_NAME: default},
        )

    async def async_step_user(self, user_input=None):
        """Choose the connection type."""
        options = [KIND_DEVICE]
        if is_hassio(self.hass):
            options.insert(0, KIND_APP)
        if user_input is not None:
            if user_input[CONF_KIND] == KIND_APP and KIND_APP in options:
                return await self.async_step_app()
            return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_KIND): SelectSelector(
                        SelectSelectorConfig(options=options, translation_key="kind")
                    )
                }
            ),
        )

    async def _async_validate_app(self, slug: str) -> None:
        """Check that the app answers."""
        url = await app_url(self.hass, slug)
        await PhoneBlockClient(
            async_get_clientsession(self.hass), url, is_app=True
        ).status()

    async def _async_validate_device(self, host: str) -> str | None:
        """Check that a network device answers; return an error key or None."""
        try:
            await PhoneBlockClient(
                async_get_clientsession(self.hass), f"http://{host}", is_app=False
            ).status()
        except PhoneBlockError as err:
            return err.code if err.code in DEVICE_ERRORS else "unknown"
        return None

    async def async_step_app(self, user_input=None):
        """Discover, validate, and save the app slug."""
        if user_input is None:
            return self.async_show_form(
                step_id="app",
                data_schema=self._name_schema(),
            )
        name = user_input[CONF_NAME].strip() or self._default_name()
        try:
            slug = find_app(self.hass)
            await self.async_set_unique_id(slug)
            self._abort_if_unique_id_configured()
            await self._async_validate_app(slug)
        except PhoneBlockError as err:
            return self.async_abort(
                reason=err.code if err.code in APP_ERRORS else "unknown"
            )
        return self.async_create_entry(
            title=name, data={CONF_KIND: KIND_APP, CONF_SLUG: slug}
        )

    async def async_step_device(self, user_input=None):
        """Validate a network device."""
        errors = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip() or self._default_name()
            try:
                host = normalize_host(user_input[CONF_HOST])
            except vol.Invalid:
                errors[CONF_HOST] = "invalid_host"
            else:
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                if (error := await self._async_validate_device(host)) is None:
                    return self.async_create_entry(
                        title=name,
                        data={CONF_KIND: KIND_DEVICE, CONF_HOST: host},
                    )
                errors["base"] = error
        default_name = self._default_name()
        return self.async_show_form(
            step_id="device",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_HOST): cv.string,
                        vol.Required(CONF_NAME, default=default_name): cv.string,
                    }
                ),
                user_input or {CONF_NAME: default_name},
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        """Change the host of a device, or find a reinstalled app again."""
        entry = self._get_reconfigure_entry()
        if entry.data[CONF_KIND] == KIND_APP:
            return await self.async_step_reconfigure_app()
        errors = {}
        if user_input is not None:
            try:
                host = normalize_host(user_input[CONF_HOST])
            except vol.Invalid:
                errors[CONF_HOST] = "invalid_host"
            else:
                if host != entry.unique_id:
                    await self.async_set_unique_id(host)
                    self._abort_if_unique_id_configured()
                if (error := await self._async_validate_device(host)) is None:
                    return self.async_update_reload_and_abort(
                        entry, unique_id=host, data_updates={CONF_HOST: host}
                    )
                errors["base"] = error
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST): cv.string}),
                user_input or {CONF_HOST: entry.data[CONF_HOST]},
            ),
            errors=errors,
        )

    async def async_step_reconfigure_app(self, user_input=None):
        """Confirm, then look for the app again (its slug can change)."""
        entry = self._get_reconfigure_entry()
        if user_input is None:
            return self.async_show_form(step_id="reconfigure_app")
        try:
            slug = find_app(self.hass)
            await self._async_validate_app(slug)
        except PhoneBlockError as err:
            return self.async_abort(
                reason=err.code if err.code in APP_ERRORS else "unknown"
            )
        if slug != entry.unique_id:
            await self.async_set_unique_id(slug)
            self._abort_if_unique_id_configured()
        return self.async_update_reload_and_abort(
            entry, unique_id=slug, data_updates={CONF_SLUG: slug}
        )
