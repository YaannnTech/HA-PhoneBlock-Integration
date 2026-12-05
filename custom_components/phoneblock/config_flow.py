"""Configuration flow for PhoneBlock."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)
from yarl import URL

from .api import PhoneBlockClient, PhoneBlockError
from .const import (
    CONF_CALL_LIMIT,
    CONF_KIND,
    CONF_SLUG,
    DEFAULT_CALL_LIMIT,
    DOMAIN,
    KIND_APP,
    KIND_DEVICE,
    MAX_CALL_LIMIT,
    MIN_CALL_LIMIT,
)
from .supervisor import app_url, find_app


def normalize_host(host: str) -> str:
    """Accept only a hostname or IP address with an optional port."""
    try:
        url = URL("http://" + host.strip())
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

    @staticmethod
    def async_get_options_flow(config_entry):
        """Create the options flow."""
        return PhoneBlockOptionsFlow()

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

    async def async_step_app(self, user_input=None):
        """Discover, validate, and save the app slug."""
        try:
            slug = find_app(self.hass)
            await self.async_set_unique_id(slug)
            self._abort_if_unique_id_configured()
            url = await app_url(self.hass, slug)
            await PhoneBlockClient(
                async_get_clientsession(self.hass), url, is_app=True
            ).status()
        except PhoneBlockError as err:
            reason = (
                err.code
                if err.code
                in {
                    "access_protection",
                    "app_not_found",
                    "app_too_old",
                    "cannot_connect",
                    "invalid_response",
                    "multiple_apps",
                }
                else "unknown"
            )
            return self.async_abort(reason=reason)
        return self.async_create_entry(
            title="PhoneBlock", data={CONF_KIND: KIND_APP, CONF_SLUG: slug}
        )

    async def async_step_device(self, user_input=None):
        """Validate a network device."""
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            try:
                await PhoneBlockClient(
                    async_get_clientsession(self.hass), f"http://{host}", is_app=False
                ).status()
            except PhoneBlockError as err:
                errors["base"] = (
                    err.code
                    if err.code
                    in {
                        "access_protection",
                        "cannot_connect",
                        "device_forbidden",
                        "invalid_response",
                    }
                    else "unknown"
                )
            else:
                return self.async_create_entry(
                    title=f"PhoneBlock ({host})",
                    data={CONF_KIND: KIND_DEVICE, CONF_HOST: host},
                )
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema({vol.Required(CONF_HOST): normalize_host}),
            errors=errors,
        )


class PhoneBlockOptionsFlow(config_entries.OptionsFlow):
    """Configure the number of recent calls."""

    async def async_step_init(self, user_input=None):
        """Choose the maximum number of calls to fetch."""
        errors = {}
        if user_input is not None:
            limit = user_input[CONF_CALL_LIMIT]
            if MIN_CALL_LIMIT <= limit <= MAX_CALL_LIMIT and float(limit).is_integer():
                return self.async_create_entry(
                    title="", data={CONF_CALL_LIMIT: int(limit)}
                )
            errors["base"] = "invalid_call_limit"
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CALL_LIMIT,
                        default=self.config_entry.options.get(
                            CONF_CALL_LIMIT, DEFAULT_CALL_LIMIT
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_CALL_LIMIT,
                            max=MAX_CALL_LIMIT,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                        )
                    )
                }
            ),
            errors=errors,
        )
