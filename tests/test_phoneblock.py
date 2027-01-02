"""Tests for PhoneBlock flows, polling, and services."""

import asyncio
import hashlib
import json
import subprocess
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

import aiohttp
import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.phoneblock.api import PhoneBlockClient, PhoneBlockError
from custom_components.phoneblock.config_flow import (
    PhoneBlockConfigFlow,
    normalize_host,
)
from custom_components.phoneblock.const import DOMAIN
from custom_components.phoneblock.coordinator import PhoneBlockCoordinator
from custom_components.phoneblock.diagnostics import async_get_config_entry_diagnostics
from custom_components.phoneblock.entity import device_id_for_entry, entry_for_device
from custom_components.phoneblock.numbers import format_numbers
from tests.conftest import BASE, STATUS


def test_entity_icon_translation_keys():
    """Provide an icon for every translated sensor and binary sensor."""
    integration = Path(__file__).parent.parent / "custom_components" / DOMAIN
    icons = json.loads((integration / "icons.json").read_text())["entity"]
    translations = json.loads((integration / "strings.json").read_text())["entity"]
    assert set(icons) == {"sensor", "binary_sensor"}
    for platform in icons:
        assert set(icons[platform]) == set(translations[platform])
    assert icons["sensor"]["calls_session"]["default"] == "mdi:phone-log-outline"


@pytest.mark.parametrize("modern", [True, False])
@pytest.mark.parametrize("found", [True, False])
def test_device_id_for_entry_uses_available_registry_api(hass, entry, modern, found):
    """Look up the entry's device using the supported registry API."""
    device = SimpleNamespace(id="device-id") if found else None
    lookup = Mock(return_value=device)
    if modern:
        legacy = Mock(side_effect=AssertionError("Deprecated lookup called"))
        registry = SimpleNamespace(
            async_get_device_by_identifier=lookup, async_get_device=legacy
        )
    else:
        registry = SimpleNamespace(async_get_device=lookup)
    with patch(
        "custom_components.phoneblock.entity.dr.async_get", return_value=registry
    ):
        assert device_id_for_entry(hass, entry) == ("device-id" if found else None)
    if modern:
        lookup.assert_called_once_with((DOMAIN, entry.entry_id), entry.entry_id)
        legacy.assert_not_called()
    else:
        lookup.assert_called_once_with({(DOMAIN, entry.entry_id)}, set())


class _DeprecatedDevice:
    """A device whose config_entries must not be read."""

    is_composite_device = False

    def __init__(self, entry_id):
        """Store the owning entry."""
        self.config_entry_id = entry_id

    @property
    def config_entries(self):
        """Fail like Home Assistant after the property is removed."""
        raise AssertionError("Deprecated property read")


@pytest.mark.parametrize("kind", ["modern", "legacy", "composite"])
@pytest.mark.parametrize("found", [True, False])
def test_entry_for_device_uses_available_property(hass, entry, kind, found):
    """Find the entry on current and older versions, and for composite devices."""
    entry_id = entry.entry_id if found else "other"
    if kind == "modern":
        device = _DeprecatedDevice(entry_id)
    elif kind == "legacy":
        device = SimpleNamespace(config_entries={entry_id, "helper"})
    else:
        device = SimpleNamespace(
            config_entry_id="helper",
            config_entries={entry_id, "helper"},
            is_composite_device=True,
        )
    registry = SimpleNamespace(async_get=Mock(return_value=device))
    with patch(
        "custom_components.phoneblock.entity.dr.async_get", return_value=registry
    ):
        result = entry_for_device(hass, [entry], "device-id")
    assert result is (entry if found else None)
    registry.async_get.assert_called_once_with("device-id")


async def test_device_lookups_do_not_use_deprecated_property(
    hass, entry, api_mock, hass_ws_client, caplog
):
    """Target a device from the card and an action without a deprecation warning."""
    api_mock.post(f"{BASE}/api/rate", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    _client, data = await _subscribe(hass, hass_ws_client, device_id=device.id)
    assert data["device_id"] == device.id
    await hass.services.async_call(
        DOMAIN,
        "report_spam",
        {"number": "+491234", "device_id": device.id},
        blocking=True,
    )
    assert "DeviceEntry.config_entries" not in caplog.text


def test_service_translations_use_whitelist_language():
    """Keep the renamed service and its number description accurate."""
    base = Path("custom_components/phoneblock")
    for language, service_name, number_description in (
        ("en", "Add to whitelist", "The phone number to add to the whitelist."),
        (
            "de",
            "Zur Whitelist hinzuf\u00fcgen",
            "Die Telefonnummer, die zur Whitelist hinzugef\u00fcgt werden soll.",
        ),
    ):
        translations = json.loads(
            (base / "translations" / f"{language}.json").read_text()
        )
        service = translations["services"]["add_to_whitelist"]
        assert service["name"] == service_name
        assert service["fields"]["number"]["description"] == number_description
        assert "rate" not in service["fields"]["number"]["description"].lower()


async def test_device_flow(hass: HomeAssistant, aioclient_mock):
    """Validate a network device before creating its entry."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    with (
        patch("custom_components.phoneblock.async_setup_entry", return_value=True),
        patch("custom_components.phoneblock.async_unload_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"kind": "device"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "phoneblock.test", "name": "  my Keller  "},
        )
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(result["result"].entry_id)
    assert result["type"] == "create_entry"
    assert result["title"] == "my Keller"
    assert result["data"]["host"].startswith("phoneblock.test")


async def test_device_flow_default_name_uses_lowest_free_suffix(hass, aioclient_mock):
    """Use the lowest unused default name when the submitted name is empty."""
    for title in ("PhoneBlock", "PhoneBlock 3"):
        MockConfigEntry(
            domain=DOMAIN,
            title=title,
            unique_id=f"{title}.test",
            data={"kind": "device", "host": f"{title}.test"},
        ).add_to_hass(hass)
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    with (
        patch("custom_components.phoneblock.async_setup_entry", return_value=True),
        patch("custom_components.phoneblock.async_unload_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"kind": "device"}
        )
        assert result["data_schema"]({"host": "phoneblock.test"})["name"] == (
            "PhoneBlock 2"
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "phoneblock.test", "name": " "}
        )
        await hass.async_block_till_done()
    assert result["title"] == "PhoneBlock 2"


async def test_reconfigure_device_host(hass, aioclient_mock):
    """Change the host of a device without losing the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PhoneBlock",
        unique_id="old.test",
        data={"kind": "device", "host": "old.test"},
    )
    entry.add_to_hass(hass)
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    with (
        patch("custom_components.phoneblock.async_setup_entry", return_value=True),
        patch("custom_components.phoneblock.async_unload_entry", return_value=True),
    ):
        result = await entry.start_reconfigure_flow(hass)
        assert result["step_id"] == "reconfigure"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "phoneblock.test"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "phoneblock.test:80"
    assert entry.unique_id == "phoneblock.test:80"
    assert entry.title == "PhoneBlock"


async def test_reconfigure_device_errors(hass, aioclient_mock):
    """Keep the old host when the new one fails or belongs to another entry."""
    for host in ("old.test", "phoneblock.test:80"):
        MockConfigEntry(
            domain=DOMAIN,
            title="PhoneBlock",
            unique_id=host,
            data={"kind": "device", "host": host},
        ).add_to_hass(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    aioclient_mock.get(
        "http://new.test/api/status", exc=aiohttp.ClientConnectionError("offline")
    )
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "new.test"}
    )
    assert result["errors"]["base"] == "cannot_connect"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "phoneblock.test"}
    )
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == "old.test"


async def test_reconfigure_app_new_slug(hass, aioclient_mock):
    """Find a reinstalled app under its new slug."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PhoneBlock",
        unique_id="old_phoneblock_dongle",
        data={"kind": "app", "slug": "old_phoneblock_dongle"},
    )
    entry.add_to_hass(hass)
    aioclient_mock.get("http://127.0.0.1:12345/api/status", json=STATUS)
    with (
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_info",
            return_value={"addons": [{"slug": "abc_phoneblock_dongle"}]},
        ),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_client",
            return_value=SimpleNamespace(
                addons=SimpleNamespace(
                    addon_info=AsyncMock(
                        return_value=SimpleNamespace(ingress_port=12345)
                    )
                )
            ),
        ),
        patch("custom_components.phoneblock.async_setup_entry", return_value=True),
        patch("custom_components.phoneblock.async_unload_entry", return_value=True),
    ):
        result = await entry.start_reconfigure_flow(hass)
        assert result["step_id"] == "reconfigure_app"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["slug"] == "abc_phoneblock_dongle"
    assert entry.unique_id == "abc_phoneblock_dongle"


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, "access_protection"), (403, "device_forbidden"), (500, "unknown")],
)
async def test_device_flow_errors(hass, aioclient_mock, status, error):
    """Report API errors during device setup."""
    aioclient_mock.get(f"{BASE}/api/status", status=status, json={"code": "unknown"})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"kind": "device"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "phoneblock.test"}
    )
    assert result["errors"]["base"] == error


async def test_device_flow_cannot_connect(hass, aioclient_mock):
    """Report a transport failure during setup."""
    aioclient_mock.get(
        f"{BASE}/api/status", exc=aiohttp.ClientConnectionError("offline")
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"kind": "device"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "phoneblock.test"}
    )
    assert result["errors"]["base"] == "cannot_connect"


async def _flow_client(hass, hass_client):
    """Return a client for the config flow HTTP API used by the frontend."""
    # The client freezes the HTTP router, so load everything with views first.
    for component in ("config", "frontend"):
        assert await async_setup_component(hass, component, {})
    return await hass_client()


async def _post_flow(client, path, data):
    """Post to the config flow HTTP API and return the serialized result."""
    response = await client.post(f"/api/config/config_entries/flow{path}", json=data)
    assert response.status == 200, await response.text()
    return await response.json()


async def test_device_flow_over_http(hass, hass_client, aioclient_mock):
    """Serialize the device form, reject a bad address, and normalize a good one."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    client = await _flow_client(hass, hass_client)
    result = await _post_flow(client, "", {"handler": DOMAIN})
    path = f"/{result['flow_id']}"
    result = await _post_flow(client, path, {"kind": "device"})
    assert result["step_id"] == "device"
    assert [field["name"] for field in result["data_schema"]] == ["host", "name"]

    bad = {"host": "http://phoneblock.test/setup", "name": "Office"}
    result = await _post_flow(client, path, bad)
    assert result["type"] == "form"
    assert result["errors"] == {"host": "invalid_host"}
    suggested = {
        field["name"]: field["description"]["suggested_value"]
        for field in result["data_schema"]
    }
    assert suggested == bad

    good = {"host": " PhoneBlock.test ", "name": "Office"}
    with patch("custom_components.phoneblock.async_setup_entry", return_value=True):
        result = await _post_flow(client, path, good)
        await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.title == "Office"
    assert entry.unique_id == "phoneblock.test:80"
    assert entry.data == {"kind": "device", "host": "phoneblock.test:80"}


async def test_reconfigure_flow_over_http(hass, hass_client, entry, aioclient_mock):
    """Serialize the address form, reject a bad address, and save a good one."""
    aioclient_mock.get("http://new.test:8080/api/status", json=STATUS)
    client = await _flow_client(hass, hass_client)
    start = {"handler": DOMAIN, "entry_id": entry.entry_id}
    result = await _post_flow(client, "", start)
    path = f"/{result['flow_id']}"
    assert result["step_id"] == "reconfigure"
    assert [field["name"] for field in result["data_schema"]] == ["host"]

    result = await _post_flow(client, path, {"host": "user@new.test"})
    assert result["errors"] == {"host": "invalid_host"}
    assert entry.data["host"] == "phoneblock.test"

    with patch("custom_components.phoneblock.async_setup_entry", return_value=True):
        result = await _post_flow(client, path, {"host": "NEW.test:8080"})
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == "new.test:8080"
    assert entry.data["host"] == "new.test:8080"


def test_invalid_host_error_is_translated():
    """Explain a rejected address in every language."""
    base = Path(__file__).parent.parent / "custom_components" / DOMAIN
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        errors = json.loads((base / name).read_text())["config"]["error"]
        assert errors["invalid_host"]


@pytest.mark.parametrize(
    "host", ["http://example.test", "user@host", "host/path", "my host", " "]
)
def test_reject_invalid_hosts(host):
    """Do not accept credentials, URLs, or paths in the host field."""
    with pytest.raises(vol.Invalid):
        normalize_host(host)


async def test_app_not_found(hass):
    """An absent Supervisor app aborts setup."""
    with (
        patch("custom_components.phoneblock.config_flow.is_hassio", return_value=True),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_info",
            return_value={"addons": []},
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"kind": "app"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": "PhoneBlock"}
        )
    assert result["reason"] == "app_not_found"


@pytest.mark.parametrize(
    ("status", "reason"), [(401, "access_protection"), (403, "app_too_old")]
)
async def test_app_flow_http_errors(hass, aioclient_mock, status, reason):
    """Explain access protection and an outdated app during setup."""
    aioclient_mock.get(
        "http://127.0.0.1:12345/api/status", status=status, text="Denied"
    )
    with (
        patch("custom_components.phoneblock.config_flow.is_hassio", return_value=True),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_info",
            return_value={"addons": [{"slug": "abc_phoneblock_dongle"}]},
        ),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_client",
            return_value=SimpleNamespace(
                addons=SimpleNamespace(
                    addon_info=AsyncMock(
                        return_value=SimpleNamespace(ingress_port=12345)
                    )
                )
            ),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"kind": "app"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": "PhoneBlock"}
        )
    assert result["reason"] == reason


@pytest.mark.parametrize(
    ("is_app", "key"), [(True, "app_too_old"), (False, "device_forbidden")]
)
async def test_forbidden_client_and_setup(hass, aioclient_mock, is_app, key):
    """Map a non-JSON 403 by connection type and preserve it in setup."""
    aioclient_mock.get(f"{BASE}/api/status", status=403, text="Forbidden")
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 0, "calls": []})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 0, "calls": []})
    client = PhoneBlockClient(async_get_clientsession(hass), BASE, is_app=is_app)
    with pytest.raises(PhoneBlockError, match=key):
        await client.status()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "app", "slug": "test"}
        if is_app
        else {"kind": "device", "host": "phoneblock.test"},
    )
    entry.add_to_hass(hass)
    entry._async_set_state(
        hass, config_entries.ConfigEntryState.SETUP_IN_PROGRESS, None
    )
    from custom_components.phoneblock import async_setup_entry

    try:
        with (
            patch("custom_components.phoneblock.app_url", return_value=BASE),
            pytest.raises(ConfigEntryNotReady) as caught,
        ):
            await async_setup_entry(hass, entry)
    finally:
        entry._async_set_state(hass, config_entries.ConfigEntryState.NOT_LOADED, None)
    assert caught.value.translation_key == key


async def test_access_protection_setup_is_translated(hass, aioclient_mock):
    """Keep the translated access protection message when setup retries."""
    aioclient_mock.get(f"{BASE}/api/status", status=401, text="Denied")
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 0, "calls": []})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 0, "calls": []})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PhoneBlock",
        data={"kind": "device", "host": "phoneblock.test"},
    )
    entry.add_to_hass(hass)
    entry._async_set_state(
        hass, config_entries.ConfigEntryState.SETUP_IN_PROGRESS, None
    )
    from custom_components.phoneblock import async_setup_entry

    try:
        with pytest.raises(ConfigEntryNotReady) as caught:
            await async_setup_entry(hass, entry)
    finally:
        entry._async_set_state(hass, config_entries.ConfigEntryState.NOT_LOADED, None)
    assert caught.value.translation_key == "access_protection"


@pytest.mark.parametrize(
    ("is_app", "key"), [(True, "app_too_old"), (False, "device_forbidden")]
)
async def test_forbidden_service(hass, entry, api_mock, is_app, key):
    """Translate a 403 from a rating request according to the connection."""
    api_mock.post(f"{BASE}/api/rate", status=403, text="Forbidden")
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    coordinator.client = PhoneBlockClient(
        async_get_clientsession(hass), BASE, is_app=is_app
    )
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            DOMAIN, "report_spam", {"number": "+491234"}, blocking=True
        )
    assert caught.value.translation_key == key


async def test_app_flow(hass, aioclient_mock):
    """Find the app and persist its slug rather than its port."""
    aioclient_mock.get("http://127.0.0.1:12345/api/status", json=STATUS)
    client = SimpleNamespace(
        addons=SimpleNamespace(
            addon_info=AsyncMock(return_value=SimpleNamespace(ingress_port=12345))
        )
    )
    with (
        patch("custom_components.phoneblock.config_flow.is_hassio", return_value=True),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_info",
            return_value={"addons": [{"slug": "abc_phoneblock_dongle"}]},
        ),
        patch(
            "custom_components.phoneblock.supervisor.get_supervisor_client",
            return_value=client,
        ),
        patch("custom_components.phoneblock.async_setup_entry", return_value=True),
        patch("custom_components.phoneblock.async_unload_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"kind": "app"}
        )
        assert result["step_id"] == "app"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": " phoneBlock Keller "}
        )
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(result["result"].entry_id)
    assert result["type"] == "create_entry"
    assert result["data"] == {"kind": "app", "slug": "abc_phoneblock_dongle"}
    assert result["title"] == "phoneBlock Keller"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("030123450066", "+49 30 123450066"),
        ("0012025550143", "+1 202-555-0143"),
        ("+4930123450044", "+49 30 123450044"),
        ("017612345678", "+49 176 12345678"),
        ("04706538", "+49 4706 538"),
        ("02244123456", "+49 2244 123456"),
        ("+12025550143", "+1 202-555-0143"),
        ("001234", "001234"),
        ("+11234", "+11234"),
        ("123", "+49 123"),
        ("1", "1"),
        ("anonymous", "anonymous"),
        ("Withheld", "Withheld"),
        ("RESTRICTED", "RESTRICTED"),
        ("private", "private"),
        ("unavailable", "unavailable"),
        ("Unknown", "Unknown"),
        ("12abc34", "12abc34"),
        ("", ""),
        (None, ""),
    ],
)
def test_format_numbers(raw, expected):
    """Format possible numbers and retain unparseable caller IDs."""
    assert format_numbers([raw], "+49", None) == [expected]


@pytest.mark.parametrize(
    ("prefix", "country", "raw", "expected"),
    [
        ("+1", "DE", "2025550143", "+1 202-555-0143"),
        (None, "DE", "030123450066", "+49 30 123450066"),
        ("", "DE", "030123450066", "+49 30 123450066"),
        ("+999", "DE", "030123450066", "+49 30 123450066"),
        ("+800", "DE", "030123450066", "+49 30 123450066"),
        ("bad", "DE", "030123450066", "+49 30 123450066"),
        (None, None, "030123450066", "030123450066"),
        (None, None, "0012025550143", "+1 202-555-0143"),
        (None, None, "+4930123450044", "+49 30 123450044"),
    ],
)
def test_number_regions(prefix, country, raw, expected):
    """Prefer a valid prefix, then the HA country, then international input only."""
    assert format_numbers([raw], prefix, country) == [expected]


@pytest.mark.parametrize(
    ("prefix", "is_set", "country", "cached_prefix", "expected"),
    [
        ("+49", True, "US", "+49", "+49 30 123450066"),
        ("+49", None, "US", "+49", "+49 30 123450066"),
        ("+49", False, "US", None, "030123450066"),
        ("", True, "DE", None, "+49 30 123450066"),
        (None, True, None, None, "030123450066"),
    ],
)
async def test_cached_dial_prefix(
    hass, entry, prefix, is_set, country, cached_prefix, expected
):
    """Use cached status prefixes and keep raw numbers intact."""
    status = {**STATUS, "dial_prefix": prefix}
    if is_set is not None:
        status["dial_prefix_set"] = is_set
    client = SimpleNamespace(
        calls=AsyncMock(
            return_value={"total": 1, "calls": [{"number": "030123450066"}]}
        ),
        status=AsyncMock(return_value=status),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    with patch.object(hass.config, "country", country):
        first = await coordinator._async_update_data()
        second = await coordinator._async_update_data()
    assert first["dial_prefix"] == cached_prefix
    assert first["calls"][0]["number"] == "030123450066"
    assert first["calls"][0]["display_number"] == expected
    assert second["calls"] == first["calls"]
    assert client.status.await_count == 2


async def test_calls_change_detection(hass, entry):
    """Fetch the full list when the newest sequence or total changes."""
    client = SimpleNamespace(
        calls=AsyncMock(
            side_effect=[
                {"total": 2, "calls": [{"seq": 10}]},
                {"total": 2, "calls": [{"seq": 10, "number": "10"}]},
                {"total": 2, "calls": [{"seq": 11}]},
                {
                    "total": 2,
                    "calls": [{"seq": 11, "number": "11"}, {"seq": 10}],
                },
            ]
        ),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    await coordinator._async_update_data()
    result = await coordinator._async_update_data()
    assert result["calls"][0]["number"] == "11"
    assert client.calls.await_args_list == [
        call(1),
        call(200),
        call(1),
        call(200),
    ]


async def test_calls_cleared_on_device(hass, entry):
    """Fetch the full list after the dongle reports its list was cleared."""
    client = SimpleNamespace(
        calls=AsyncMock(
            side_effect=[
                {"total": 2, "calls": [{"seq": 10}]},
                {"total": 2, "calls": [{"seq": 10, "number": "10"}, {"seq": 9}]},
                {"total": 0, "calls": []},
                {"total": 0, "calls": []},
            ]
        ),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    await coordinator._async_update_data()
    result = await coordinator._async_update_data()
    assert result["total"] == 0
    assert result["calls"] == []
    assert client.calls.await_args_list == [
        call(1),
        call(200),
        call(1),
        call(200),
    ]


async def test_calls_sequence_reset_fetches_full_list(hass, entry):
    """Fetch the full list if the dongle restarts its call sequence."""
    client = SimpleNamespace(
        calls=AsyncMock(
            side_effect=[
                {"total": 2, "calls": [{"seq": 10}]},
                {"total": 2, "calls": [{"seq": 10, "number": "10"}, {"seq": 9}]},
                {"total": 2, "calls": [{"seq": 1}]},
                {"total": 2, "calls": [{"seq": 1, "number": "1"}, {"seq": 0}]},
            ]
        ),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    await coordinator._async_update_data()
    result = await coordinator._async_update_data()
    assert result["calls"][0]["number"] == "1"
    assert client.calls.await_args_list == [
        call(1),
        call(200),
        call(1),
        call(200),
    ]


async def test_missing_call_sequence_fetches_full_list_each_time(hass, entry):
    """Fall back to a full fetch whenever the newest call has no sequence."""
    client = SimpleNamespace(
        calls=AsyncMock(
            side_effect=[
                {"total": 1, "calls": [{"seq": 10}]},
                {"total": 1, "calls": [{"seq": 10, "number": "10"}]},
                {"total": 1, "calls": [{"number": "10"}]},
                {"total": 1, "calls": [{"number": "10"}]},
                {"total": 1, "calls": [{"number": "10"}]},
                {"total": 1, "calls": [{"number": "10"}]},
            ]
        ),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    await coordinator._async_update_data()
    await coordinator._async_update_data()
    await coordinator._async_update_data()
    assert client.calls.await_args_list == [
        call(1),
        call(200),
        call(1),
        call(200),
        call(1),
        call(200),
    ]


async def test_coordinator_poll_interval(hass, entry):
    """Poll the dongle every 60 seconds."""
    coordinator = PhoneBlockCoordinator(hass, entry, SimpleNamespace())
    assert coordinator.update_interval.total_seconds() == 60


async def test_unchanged_calls_skip_full_fetch_and_card_update(
    hass, entry, aioclient_mock, hass_ws_client
):
    """Return the same data object and send no card update if calls are unchanged."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1",
        json={"total": 1, "calls": [{"seq": 5}]},
    )
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=200",
        json={"total": 1, "calls": [{"seq": 5, "number": "123"}]},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    previous_data = coordinator.data
    client, first = await _subscribe(hass, hass_ws_client)
    assert first["calls"][0]["number"] == "123"
    coordinator.client.calls = AsyncMock(
        return_value={"total": 1, "calls": [{"seq": 5, "number": "123"}]}
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.client.calls.await_args_list == [call(1)]
    assert coordinator.data is previous_data
    await _assert_no_message(client)


async def test_full_refresh_after_fifteen_minutes(hass, entry, aioclient_mock):
    """Refetch the whole list after 15 minutes even without a new call."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1",
        json={"total": 1, "calls": [{"seq": 5}]},
    )
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=200",
        json={"total": 1, "calls": [{"seq": 5, "number": "123"}]},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    unchanged = {"total": 1, "calls": [{"seq": 5, "number": "123"}]}
    coordinator.client.calls = AsyncMock(return_value=unchanged)

    # Just before the limit: only the cheap check.
    coordinator._full_time -= 899
    await coordinator.async_refresh()
    assert coordinator.client.calls.await_args_list == [call(1)]

    # After 15 minutes: the full list again, although seq is unchanged.
    coordinator.client.calls.reset_mock()
    coordinator._full_time -= 2
    await coordinator.async_refresh()
    assert coordinator.client.calls.await_args_list == [call(1), call(200)]


async def test_dial_prefix_refresh(hass, entry):
    """Apply a changed prefix after status invalidation."""
    client = SimpleNamespace(
        calls=AsyncMock(
            return_value={
                "total": 1,
                "calls": [{"number": "2025550143", "seq": 1}],
            }
        ),
        status=AsyncMock(
            side_effect=[
                {**STATUS, "dial_prefix": "+49", "dial_prefix_set": True},
                {**STATUS, "dial_prefix": "+1", "dial_prefix_set": True},
            ]
        ),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    with patch.object(hass.config, "country", None):
        first = await coordinator._async_update_data()
        coordinator.invalidate_status()
        second = await coordinator._async_update_data()
    assert first["calls"][0]["display_number"] != "+1 202-555-0143"
    assert second["calls"][0]["display_number"] == "+1 202-555-0143"
    assert second["dial_prefix"] == "+1"
    assert client.status.await_count == 2
    assert client.calls.await_args_list == [call(1), call(200), call(1)]


async def test_fetch_time_kept_on_status_refresh(hass, entry, aioclient_mock):
    """Keep the original call sample time until the next full fetch."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [{"seq": 5}]}
    )
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=200",
        json={"total": 1, "calls": [{"seq": 5, "number": "123", "age_s": 120}]},
    )
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=200",
        json={"total": 1, "calls": [{"seq": 5, "number": "123", "age_s": 120}]},
    )
    clock = SimpleNamespace(monotonic=lambda: 0, time=lambda: clock.now, now=1000)
    with patch("custom_components.phoneblock.coordinator.time", clock):
        assert await hass.config_entries.async_setup(entry.entry_id)
        coordinator = entry.runtime_data
        assert coordinator.data["fetched_at"] == 1000
        clock.now = 1100
        coordinator.invalidate_status()
        await coordinator.async_refresh()
        assert coordinator.data["fetched_at"] == 1000
        clock.now = 1200
        coordinator.force_full_fetch()
        await coordinator.async_refresh()
        assert coordinator.data["fetched_at"] == 1200


async def test_card_calls(hass, entry, aioclient_mock, hass_ws_client):
    """Ignore old limit options and send the card the cleaned call list."""
    rows = [
        {
            "number": str(i),
            "assessment": "spam_list",
            "display": "SPAM: Sales",
            "epoch_s": 1,
            "label": "(DE) 0123",
            "location": "Berlin",
            "wildcard": True,
            "direct_votes": 2,
            "range_votes": 3,
            "secret": "x",
        }
        for i in range(25)
    ]
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1", json={"total": 25, "calls": rows[:1]}
    )
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 25, "calls": rows})
    hass.config_entries.async_update_entry(entry, options={"call_limit": 5})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    _client, data = await _subscribe(hass, hass_ws_client)
    assert len(data["calls"]) == 25
    assert data["calls"][0]["display_number"] == "0"
    assert data["calls"][0]["number"] == "0"
    assert data["calls"][0]["display"] == "SPAM: Sales"
    assert data["calls"][0]["assessment"] == "spam_list"
    assert "secret" not in data["calls"][0]
    assert "location" not in data["calls"][0]
    assert {
        key: data["calls"][0][key]
        for key in ("label", "wildcard", "direct_votes", "range_votes")
    } == {
        "label": "(DE) 0123",
        "wildcard": True,
        "direct_votes": 2,
        "range_votes": 3,
    }
    assert entry.runtime_data.data["total"] == 25


def test_options_flow_removed():
    """Do not expose an options flow for the integration."""
    assert "async_get_options_flow" not in PhoneBlockConfigFlow.__dict__


async def test_card_url_tracks_file_content(hass, tmp_path):
    """Use a content hash that changes when the card changes."""
    from custom_components.phoneblock import async_setup

    card = tmp_path / "card.js"
    with (
        patch("custom_components.phoneblock.CARD_PATH", card),
        patch.object(
            hass, "http", SimpleNamespace(async_register_static_paths=AsyncMock())
        ),
        patch("homeassistant.components.frontend.add_extra_js_url") as add_url,
        patch("homeassistant.components.frontend.remove_extra_js_url") as remove_url,
    ):
        urls = []
        for content in (b"first card", b"second card"):
            card.write_bytes(content)
            assert await async_setup(hass, {})
            urls.append(
                "/phoneblock/phoneblock-calls-card.js?v="
                + hashlib.sha256(content).hexdigest()
            )
            assert add_url.call_args.args[1] == urls[-1]
        # A changed card replaces the old URL instead of adding a second one.
        remove_url.assert_called_once_with(hass, urls[0])


@pytest.mark.parametrize(
    "service,path",
    [("report_spam", "/api/rate"), ("add_to_whitelist", "/api/whitelist")],
)
async def test_service_success(hass, entry, api_mock, service, path):
    """Send the correct form and force a full refresh after each action."""
    api_mock.post(f"{BASE}{path}", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    coordinator.client.calls = AsyncMock(return_value={"total": 0, "calls": []})
    coordinator.client.status = AsyncMock(return_value=STATUS)
    await hass.services.async_call(
        DOMAIN, service, {"number": "+491234"}, blocking=True
    )
    assert coordinator.client.calls.await_args_list == [call(1), call(200)]
    assert coordinator._status_generation == 1
    request = next(
        call for call in api_mock.mock_calls if str(call[1]) == f"{BASE}{path}"
    )
    assert request[0] == "POST"
    assert request[2] == (
        {"number": "+491234", "rating": "B_MISSED"}
        if service == "report_spam"
        else {"number": "+491234"}
    )


async def test_service_refreshes_status(hass, entry, api_mock):
    """Fetch status again after a successful service call."""
    api_mock.post(f"{BASE}/api/rate", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.services.async_call(
        DOMAIN, "report_spam", {"number": "+491234"}, blocking=True
    )
    status_requests = [
        call for call in api_mock.mock_calls if str(call[1]) == f"{BASE}/api/status"
    ]
    assert len(status_requests) == 2


async def test_overlapping_actions_refresh_latest_status(hass, entry, api_mock):
    """Keep the second action's status when it finishes during a refresh."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    status_started = asyncio.Event()
    release_status = asyncio.Event()
    second_rated = asyncio.Event()
    token_set = False

    async def rate(number, *, spam):
        nonlocal token_set
        if number == "+492222":
            token_set = True
            second_rated.set()

    async def status():
        snapshot = token_set
        if not status_started.is_set():
            status_started.set()
            await release_status.wait()
        return {
            "phoneblock": {"token_set": snapshot},
            "phonebook": {"available": False},
        }

    with (
        patch.object(coordinator.client, "rate", side_effect=rate),
        patch.object(coordinator.client, "status", side_effect=status) as fetch_status,
    ):
        first = asyncio.create_task(
            hass.services.async_call(
                DOMAIN, "report_spam", {"number": "+491111"}, blocking=True
            )
        )
        second = None
        try:
            await asyncio.wait_for(status_started.wait(), 2)
            second = asyncio.create_task(
                hass.services.async_call(
                    DOMAIN, "report_spam", {"number": "+492222"}, blocking=True
                )
            )
            await asyncio.wait_for(second_rated.wait(), 2)
            async with asyncio.timeout(2):
                while coordinator._status_generation < 2:
                    await asyncio.sleep(0)
            release_status.set()
            await asyncio.wait_for(asyncio.gather(first, second), 2)
            assert fetch_status.await_count == 2
            assert coordinator.data["phoneblock"]["token_set"] is True
            assert coordinator._fetched_generation == coordinator._status_generation
        finally:
            release_status.set()
            for task in (first, second):
                if task and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)


async def test_overlapping_actions_refresh_latest_calls(hass, entry, api_mock):
    """Do not lose a forced refresh while an older full fetch is in flight."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    full_started = asyncio.Event()
    release_full = asyncio.Event()
    second_rated = asyncio.Event()
    rating = "old"

    async def rate(number, *, spam):
        nonlocal rating
        if number == "+492222":
            rating = "new"
            second_rated.set()

    async def calls(limit):
        snapshot = rating
        if limit == 200 and not full_started.is_set():
            full_started.set()
            await release_full.wait()
        return {
            "total": 1,
            "calls": [{"seq": 1, "number": "123", "assessment": snapshot}],
        }

    with (
        patch.object(coordinator.client, "rate", side_effect=rate),
        patch.object(coordinator.client, "calls", side_effect=calls) as fetch_calls,
    ):
        first = asyncio.create_task(
            hass.services.async_call(
                DOMAIN, "report_spam", {"number": "+491111"}, blocking=True
            )
        )
        second = None
        try:
            await asyncio.wait_for(full_started.wait(), 2)
            second = asyncio.create_task(
                hass.services.async_call(
                    DOMAIN, "report_spam", {"number": "+492222"}, blocking=True
                )
            )
            await asyncio.wait_for(second_rated.wait(), 2)
            async with asyncio.timeout(2):
                while coordinator._status_generation < 2:
                    await asyncio.sleep(0)
            release_full.set()
            await asyncio.wait_for(asyncio.gather(first, second), 2)
            assert fetch_calls.await_args_list == [
                call(1),
                call(200),
                call(1),
                call(200),
            ]
            assert coordinator.data["calls"][0]["assessment"] == "new"
        finally:
            release_full.set()
            for task in (first, second):
                if task and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)


async def test_status_polling(hass, entry):
    """Poll calls and status on every refresh."""
    client = SimpleNamespace(
        calls=AsyncMock(return_value={"total": 0, "calls": []}),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    clock = SimpleNamespace(monotonic=lambda: clock.now, time=lambda: clock.now, now=0)
    with patch("custom_components.phoneblock.coordinator.time", clock):
        assert (await coordinator._async_update_data())["phoneblock"][
            "token_set"
        ] is True
        clock.now = 599
        await coordinator._async_update_data()
        assert client.status.await_count == 2
        clock.now = 600
        await coordinator._async_update_data()
        assert client.status.await_count == 3
        coordinator.invalidate_status()
        await coordinator._async_update_data()
        assert client.status.await_count == 4
        await coordinator._async_update_data()
        assert client.status.await_count == 5
    assert client.calls.await_args_list == [
        call(1),
        call(200),
        call(1),
        call(1),
        call(1),
        call(1),
    ]


async def test_status_invalidation_during_fetch(hass, entry):
    """Do not lose a successful action that finishes during a status fetch."""
    client = SimpleNamespace(
        calls=AsyncMock(return_value={"total": 0, "calls": []}),
        status=AsyncMock(),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)

    async def status():
        if client.status.await_count == 1:
            coordinator.invalidate_status()
        return STATUS

    client.status.side_effect = status
    await coordinator._async_update_data()
    await coordinator._async_update_data()
    assert client.status.await_count == 2


def _entity_state(hass, entry, platform, key):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        platform, DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id is not None
    return hass.states.get(entity_id)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("PhoneBlock", "sensor.phoneblock_calls_all_time"),
        ("phoneBlock", "sensor.phoneblock_calls_all_time"),
        ("Keller", "sensor.phoneblock_keller_calls_all_time"),
        ("Fritzbox Keller", "sensor.phoneblock_fritzbox_keller_calls_all_time"),
        ("PhoneBlock Keller", "sensor.phoneblock_keller_calls_all_time"),
        ("PHONEBLOCK-Keller", "sensor.phoneblock_keller_calls_all_time"),
        ("PhoneBlockKeller", "sensor.phoneblock_keller_calls_all_time"),
    ],
)
async def test_sensor_entity_ids_follow_device_name(
    hass, entry, api_mock, title, expected
):
    """Derive entity IDs from names after one optional PhoneBlock prefix."""
    hass.config_entries.async_update_entry(entry, title=title)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert _entity_state(hass, entry, "sensor", "calls_all_time").entity_id == expected


async def test_sensor_entity_id_registry_wins_and_collision_suffixes(
    hass, entry, api_mock
):
    """Keep registered IDs and suffix a new requested ID occupied elsewhere."""
    registry = er.async_get(hass)
    custom = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_calls_all_time",
        suggested_object_id="my_phoneblock_calls",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "sensor",
        "another_integration",
        "occupied",
        suggested_object_id="phoneblock_blocked_all_time",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert _entity_state(hass, entry, "sensor", "calls_all_time").entity_id == (
        custom.entity_id
    )
    assert (
        _entity_state(hass, entry, "sensor", "blocked_all_time").entity_id
        == "sensor.phoneblock_blocked_all_time_2"
    )


def test_sensor_keys_match_english_name_slugs():
    """Keep all translation keys aligned with their established English slugs."""
    strings = json.loads(Path("custom_components/phoneblock/strings.json").read_text())
    for entities in strings["entity"].values():
        for key, definition in entities.items():
            assert slugify(definition["name"]) == key


async def test_blocked_sensor_rename_moves_default_entity_ids(hass, entry, api_mock):
    """Rename the Spam blocked keys and their default entity IDs."""
    registry = er.async_get(hass)
    default_all_time = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_spam_blocked_all_time",
        suggested_object_id="phoneblock_spam_blocked_all_time",
        config_entry=entry,
    )
    custom_session = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_spam_blocked_session",
        suggested_object_id="my_blocked_counter",
        config_entry=entry,
    )
    assert default_all_time.entity_id == "sensor.phoneblock_spam_blocked_all_time"

    assert await hass.config_entries.async_setup(entry.entry_id)

    all_time = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_blocked_all_time"
    )
    assert all_time == "sensor.phoneblock_blocked_all_time"
    assert registry.async_get("sensor.phoneblock_spam_blocked_all_time") is None
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_blocked_session"
        )
        == custom_session.entity_id
    )


async def test_blocked_sensor_rename_keeps_entity_id_when_target_taken(
    hass, entry, api_mock
):
    """Keep the old entity ID when another entity already uses the new one."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        "another_integration",
        "occupied",
        suggested_object_id="phoneblock_blocked_all_time",
    )
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_spam_blocked_all_time",
        suggested_object_id="phoneblock_spam_blocked_all_time",
        config_entry=entry,
    )

    assert await hass.config_entries.async_setup(entry.entry_id)

    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_blocked_all_time"
        )
        == old.entity_id
    )


async def test_blocked_sensor_rename_skips_target_used_by_a_state(
    hass, entry, api_mock
):
    """A state without a registry entry blocks the new ID; setup still works."""
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_spam_blocked_all_time",
        suggested_object_id="phoneblock_spam_blocked_all_time",
        config_entry=entry,
    )
    hass.states.async_set("sensor.phoneblock_blocked_all_time", "1")

    assert await hass.config_entries.async_setup(entry.entry_id)

    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_blocked_all_time"
        )
        == old.entity_id
    )


async def test_sensor_unique_id_migration_preserves_entity_ids(hass, entry, api_mock):
    """Migrate old sensor keys while preserving customized entity IDs."""
    migrations = {
        "total_calls": "calls_all_time",
        "spam_blocked": "blocked_all_time",
        "legitimate_calls": "legitimate_all_time",
        "call_errors": "errors_all_time",
        "total_calls_session": "calls_session",
        "legitimate_calls_session": "legitimate_session",
        "call_errors_session": "errors_session",
        "community_blocklist_size": "community_blocklist",
        "personal_blocklist_size": "personal_blocklist",
        "spam_blocked_session": "blocked_session",
    }
    registry = er.async_get(hass)
    entity_ids = {}
    for old_key in migrations:
        entity_ids[old_key] = registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{entry.entry_id}_{old_key}",
            suggested_object_id=f"custom_{old_key}",
            config_entry=entry,
        ).entity_id
    unrecognized = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_total_calls_extra",
        suggested_object_id="custom_unrecognized",
        config_entry=entry,
    )
    binary_sensor = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{entry.entry_id}_total_calls",
        suggested_object_id="custom_binary_sensor",
        config_entry=entry,
    )
    other_platform = registry.async_get_or_create(
        "sensor",
        "another_integration",
        f"{entry.entry_id}_total_calls",
        suggested_object_id="custom_other_platform",
        config_entry=entry,
    )

    assert await hass.config_entries.async_setup(entry.entry_id)

    for old_key, new_key in migrations.items():
        entity_id = entity_ids[old_key]
        assert (
            registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_{old_key}"
            )
            is None
        )
        assert (
            registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_{new_key}"
            )
            == entity_id
        )
    assert (
        registry.async_get(unrecognized.entity_id).unique_id == unrecognized.unique_id
    )
    assert (
        registry.async_get(binary_sensor.entity_id).unique_id == binary_sensor.unique_id
    )
    assert registry.async_get(other_platform.entity_id).unique_id == (
        other_platform.unique_id
    )
    assert (
        len(
            [
                entity
                for entity in registry.entities.get_entries_for_config_entry_id(
                    entry.entry_id
                )
                if entity.domain == "sensor" and entity.platform == DOMAIN
            ]
        )
        == 14
    )


async def test_sensor_unique_id_migration_is_idempotent(hass, entry, api_mock):
    """Leave migrated sensor IDs unchanged on subsequent setup."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_total_calls",
        suggested_object_id="custom_total_calls",
        config_entry=entry,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    before = {
        entity.unique_id: entity.entity_id
        for entity in registry.entities.get_entries_for_config_entry_id(entry.entry_id)
    }

    assert await hass.config_entries.async_reload(entry.entry_id)

    after = {
        entity.unique_id: entity.entity_id
        for entity in registry.entities.get_entries_for_config_entry_id(entry.entry_id)
    }
    assert after == before


async def test_sensor_unique_id_migration_conflict_does_not_raise(
    hass, entry, api_mock, caplog
):
    """Keep the old ID and log when a target unique ID already exists."""
    registry = er.async_get(hass)
    old_entity = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_total_calls",
        suggested_object_id="custom_total_calls",
        config_entry=entry,
    )
    new_entity = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_calls_all_time",
        suggested_object_id="custom_calls_all_time",
        config_entry=entry,
    )

    with caplog.at_level("WARNING", logger="custom_components.phoneblock"):
        assert await hass.config_entries.async_setup(entry.entry_id)

    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_total_calls")
        == old_entity.entity_id
    )
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_calls_all_time"
        )
        == new_entity.entity_id
    )
    assert "already exists" in caplog.text


async def test_call_counters_seed_refresh_and_reload(hass, entry, aioclient_mock):
    """Count first assessments once and persist totals across entry reloads."""
    assessments = [
        "spam",
        "spam_list",
        "blacklist",
        "name_pattern",
        "error",
        "test",
        "legitimate",
        "suspect",
        "unknown",
        "other",
        "anonymous",
    ]
    rows = [
        {"seq": seq, "assessment": assessment, "number": str(seq)}
        for seq, assessment in enumerate(assessments, 1)
    ][::-1]
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1", json={"total": 11, "calls": rows[:1]}
    )
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 11, "calls": rows})
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    expected = {"last_seq": 11, "all": 10, "blocked": 5, "let_through": 4, "errors": 1}
    assert coordinator.counters == expected
    for key, value in (
        ("calls_all_time", 10),
        ("blocked_all_time", 5),
        ("legitimate_all_time", 4),
        ("errors_all_time", 1),
    ):
        state = _entity_state(hass, entry, "sensor", key)
        assert state.state == str(value)
        assert state.attributes["state_class"] == "total_increasing"
        assert "unit_of_measurement" not in state.attributes

    changed = [{"seq": 12, "assessment": "spam"}, *rows]
    changed[-1]["assessment"] = "legitimate"
    summary = coordinator._summarize_calls(rows)
    assert summary["assessments"]["anonymous"] == 1
    coordinator.client.calls = AsyncMock(return_value={"total": 12, "calls": changed})
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    assert coordinator.counters == {**expected, "last_seq": 12, "all": 11, "blocked": 6}
    await hass.config_entries.async_unload(entry.entry_id)
    with patch.object(
        PhoneBlockClient,
        "calls",
        new=AsyncMock(return_value={"total": 12, "calls": changed}),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.counters == {
        **expected,
        "last_seq": 12,
        "all": 11,
        "blocked": 6,
    }
    store = entry.runtime_data.store
    await hass.config_entries.async_remove(entry.entry_id)
    assert await store.async_load() is None


async def test_session_counters_and_reset(hass, entry, aioclient_mock):
    """Expose status counters independently of the persistent call counts."""
    status = {
        **STATUS,
        "counters": {"total": 12, "spam_blocked": 4, "legitimate": 7, "errors": 1},
    }
    row = {"seq": 1, "assessment": "spam"}
    aioclient_mock.get(f"{BASE}/api/status", json=status)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [row]})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 1, "calls": [row]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    registry = er.async_get(hass)
    for key, value in (
        ("calls_session", 12),
        ("blocked_session", 4),
        ("legitimate_session", 7),
        ("errors_session", 1),
    ):
        state = _entity_state(hass, entry, "sensor", key)
        assert state.state == str(value)
        assert "state_class" not in state.attributes
        assert registry.async_get(state.entity_id).entity_category == "diagnostic"

    all_time = _entity_state(hass, entry, "sensor", "blocked_all_time")
    assert all_time.entity_id == "sensor.phoneblock_blocked_all_time"
    assert all_time.state == "1"
    entry.runtime_data.client.status = AsyncMock(
        return_value={**status, "counters": dict.fromkeys(status["counters"], 0)}
    )
    await entry.runtime_data.async_refresh()
    assert _entity_state(hass, entry, "sensor", "blocked_session").state == "0"
    assert _entity_state(hass, entry, "sensor", "blocked_all_time").state == "1"
    assert entry.runtime_data.counters["all"] == 1


@pytest.mark.parametrize("invalid", [None, -1, True, 1.5, "1"])
async def test_invalid_session_counters(hass, entry, api_mock, invalid):
    """Reject missing, negative and non-integer session counter values."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    entry.runtime_data.client.status = AsyncMock(
        return_value={
            **STATUS,
            "counters": dict.fromkeys(
                ("total", "spam_blocked", "legitimate", "errors"), invalid
            ),
        }
    )
    await entry.runtime_data.async_refresh()
    for key in (
        "calls_session",
        "blocked_session",
        "legitimate_session",
        "errors_session",
    ):
        assert _entity_state(hass, entry, "sensor", key).state == "unknown"


@pytest.mark.parametrize("counters", [None, [], {}])
async def test_missing_session_counters(hass, entry, api_mock, counters):
    """Treat absent or malformed session counter sections as unknown."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    entry.runtime_data.client.status = AsyncMock(
        return_value={**STATUS, "counters": counters}
    )
    await entry.runtime_data.async_refresh()
    for key in (
        "calls_session",
        "blocked_session",
        "legitimate_session",
        "errors_session",
    ):
        assert _entity_state(hass, entry, "sensor", key).state == "unknown"


ZERO = {"last_seq": 0, "all": 0, "blocked": 0, "let_through": 0, "errors": 0}


async def test_counter_gap_and_reset(hass, entry, caplog):
    """Log a gap once, count what is listed, and keep totals on a sequence reset."""
    client = SimpleNamespace(calls=AsyncMock(), status=AsyncMock(return_value=STATUS))
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    coordinator.counters = {**ZERO, "last_seq": 1, "all": 1, "let_through": 1}
    rows = [{"seq": seq, "assessment": "spam"} for seq in range(250, 200, -1)]
    client.calls.side_effect = [
        {"total": 50, "calls": rows[:1]},
        {"total": 50, "calls": rows},
        {"total": 1, "calls": [{"seq": 1}]},
        {"total": 1, "calls": [{"seq": 1, "assessment": "error"}]},
    ]
    with caplog.at_level("INFO", logger="custom_components.phoneblock.coordinator"):
        await coordinator._async_update_data()
    assert client.calls.await_args_list == [call(1), call(200)]
    assert coordinator.counters == {
        "last_seq": 250,
        "all": 51,
        "blocked": 50,
        "let_through": 1,
        "errors": 0,
    }
    assert caplog.text.count("Call sequence gap") == 1
    await coordinator._async_update_data()
    assert coordinator.counters["last_seq"] == 1
    assert coordinator.counters["all"] == 52


async def test_counter_reset_counts_all_listed_rows(hass, entry, caplog):
    """Count every retained row after a reset, without logging a gap."""
    rows = [{"seq": seq, "assessment": "unknown"} for seq in range(150, 0, -1)]
    client = SimpleNamespace(
        calls=AsyncMock(return_value={"total": 150, "calls": rows}),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    coordinator.counters = {**ZERO, "last_seq": 1000, "all": 5, "let_through": 5}
    with caplog.at_level("INFO", logger="custom_components.phoneblock.coordinator"):
        await coordinator._async_update_data()
    assert coordinator.counters["all"] == 155
    assert coordinator.counters["last_seq"] == 150
    assert "Call sequence gap" not in caplog.text


async def test_empty_first_fetch_still_seeds_later(hass, entry):
    """An empty fetch leaves counters unknown so the next fetch seeds."""
    rows = [{"seq": seq, "assessment": "unknown"} for seq in range(150, 0, -1)]
    client = SimpleNamespace(
        calls=AsyncMock(return_value={"total": 0, "calls": []}),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    await coordinator._async_update_data()
    assert coordinator.counters is None
    client.calls.return_value = {"total": 150, "calls": rows}
    await coordinator._async_update_data()
    assert coordinator.counters["all"] == 150


async def test_unload_during_refresh_does_not_save_stale_totals(
    hass, entry, aioclient_mock
):
    """Wait for a running refresh, flush its totals, and ignore later counting."""
    row = {"seq": 1, "assessment": "spam"}
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [row]})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 1, "calls": [row]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    started = asyncio.Event()
    release = asyncio.Event()
    newer = [{"seq": 2, "assessment": "spam"}, row]

    async def calls(limit):
        if limit == 200:
            started.set()
            await release.wait()
        return {"total": 2, "calls": newer}

    coordinator.client.calls = calls
    refresh = hass.async_create_task(coordinator.async_refresh())
    await started.wait()
    unload = hass.async_create_task(hass.config_entries.async_unload(entry.entry_id))
    await asyncio.sleep(0)
    release.set()
    assert await unload
    await refresh
    saved = await coordinator.store.async_load()
    assert saved["last_seq"] == 2
    assert saved["all"] == 2
    coordinator._count_calls([{"seq": 3, "assessment": "spam"}])
    assert coordinator.counters["last_seq"] == 2
    assert await coordinator.store.async_load() == saved
    with patch.object(
        PhoneBlockClient,
        "calls",
        new=AsyncMock(return_value={"total": 2, "calls": newer}),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.counters["all"] == 2


async def test_seed_includes_calls_beyond_card_limit(hass, entry):
    """Seed from all 200 calls while keeping the card limited to 100."""
    rows = [{"seq": seq, "assessment": "legitimate"} for seq in range(200, 0, -1)]
    client = SimpleNamespace(
        calls=AsyncMock(return_value={"total": 200, "calls": rows}),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    result = await coordinator._async_update_data()
    assert client.calls.await_args_list == [call(1), call(200)]
    assert len(result["calls"]) == 100
    assert coordinator.counters["all"] == 200
    assert "seq" not in result["calls"][0]


async def test_counters_missing_and_duplicate_sequences(hass, entry):
    """Leave counters unknown without integer sequences and deduplicate rows."""
    client = SimpleNamespace(
        calls=AsyncMock(
            return_value={
                "total": 3,
                "calls": [{"seq": None}, {"seq": "1"}, {"seq": True}],
            }
        ),
        status=AsyncMock(return_value=STATUS),
    )
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    result = await coordinator._async_update_data()
    assert result["counters"] is None
    client.calls.return_value = {
        "total": 3,
        "calls": [
            {"seq": 2, "assessment": "test"},
            {"seq": 1, "assessment": "spam"},
            {"seq": 1, "assessment": "legitimate"},
        ],
    }
    await coordinator._async_update_data()
    assert coordinator.counters == {
        "last_seq": 2,
        "all": 1,
        "blocked": 1,
        "let_through": 0,
        "errors": 0,
    }


@pytest.mark.parametrize("epoch", [None, 0, -1, 2**63 - 1])
async def test_last_call_invalid_time(hass, entry, aioclient_mock, epoch):
    """Expose an unknown timestamp for absent or invalid call times."""
    row = {"seq": 1, "epoch_s": epoch, "number": "030123456", "assessment": "spam"}
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [row]})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 1, "calls": [row]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = _entity_state(hass, entry, "sensor", "last_call")
    assert state.state == "unknown"
    assert state.attributes["number"] == row["number"]


async def test_last_call_and_empty_list(hass, entry, aioclient_mock):
    """Expose a recorded newest call, then clear its attributes with the list."""
    row = {
        "seq": 4,
        "epoch_s": 1700000000,
        "number": "030123456",
        "display": "Caller",
        "assessment": "name_pattern",
    }
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [row]})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 1, "calls": [row]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = _entity_state(hass, entry, "sensor", "last_call")
    assert datetime.fromisoformat(state.state) == datetime.fromtimestamp(
        1700000000, UTC
    )
    assert {
        key: state.attributes[key]
        for key in (
            "seq",
            "number",
            "display_number",
            "display",
            "assessment",
            "blocked",
            "device_id",
        )
    } == {
        "seq": 4,
        "number": "030123456",
        "display_number": "+49 30 123456",
        "display": "Caller",
        "assessment": "name_pattern",
        "blocked": True,
        "device_id": dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )[0].id,
    }
    coordinator = entry.runtime_data
    coordinator.client.calls = AsyncMock(return_value={"total": 0, "calls": []})
    await coordinator.async_refresh()
    state = _entity_state(hass, entry, "sensor", "last_call")
    assert state.state == "unknown"
    assert "number" not in state.attributes


async def test_diagnostics_redaction_and_error(hass, entry, aioclient_mock):
    """Redact private values and return API errors without call details."""
    row = {
        "seq": 1,
        "number": "+49123456789",
        "display": "Private Name",
        "assessment": "spam",
    }
    status = {
        **STATUS,
        "ip_address": "192.0.2.10",
        "webhook": {"url": "https://example.test/secret"},
        "phonebook": {"name": "Private Name"},
    }
    aioclient_mock.get(f"{BASE}/api/status", json=status)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [row]})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 1, "calls": [row]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diagnostics, default=str)
    for private in (
        "+49123456789",
        "Private Name",
        "192.0.2.10",
        "https://example.test/secret",
        "phoneblock.test",
    ):
        assert private not in text
    assert diagnostics["calls"] == {
        "assessments": {"spam": 1},
        "newest_seq": 1,
        "oldest_seq": 1,
    }
    assert diagnostics["counters"]["blocked"] == 1
    entry.runtime_data.client.status = AsyncMock(
        side_effect=PhoneBlockError("cannot_connect")
    )
    assert (await async_get_config_entry_diagnostics(hass, entry))["raw_status"] == {
        "error": "cannot_connect"
    }
    entry.runtime_data.client.status = AsyncMock(
        side_effect=PhoneBlockError("https://example.test/secret 12345")
    )
    assert (await async_get_config_entry_diagnostics(hass, entry))["raw_status"] == {
        "error": "unknown_error"
    }


async def test_status_entities_and_firmware(hass, entry, api_mock):
    """Expose status values and update the device version when it changes."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    states = {
        key: _entity_state(hass, entry, "sensor", key)
        for key in (
            "community_blocklist",
            "personal_blocklist",
            "last_blocklist_check",
        )
    }
    assert [states[key].state for key in states if key != "last_blocklist_check"] == [
        "5547",
        "18",
    ]
    expected = datetime.fromtimestamp((1796489473 - 55978) // 60 * 60, UTC)
    assert datetime.fromisoformat(states["last_blocklist_check"].state) == expected
    for key in ("community_blocklist", "personal_blocklist"):
        assert states[key].attributes["state_class"] == "measurement"
    assert states["last_blocklist_check"].attributes["device_class"] == "timestamp"
    entity_registry = er.async_get(hass)
    for key in (
        "community_blocklist",
        "personal_blocklist",
        "last_blocklist_check",
    ):
        entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}"
        )
        assert entity_registry.async_get(entity_id).entity_category == "diagnostic"
    sip = _entity_state(hass, entry, "binary_sensor", "sip_registration")
    assert sip.state == "off"
    assert entity_registry.async_get(sip.entity_id).entity_category is None
    assert _entity_state(hass, entry, "binary_sensor", "account").state == "off"
    assert _entity_state(hass, entry, "sensor", "blocklist_update").state in (
        "current",
        "outdated",
    )
    assert (
        entity_registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_calls")
        is None
    )
    device = next(
        device
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
        if (DOMAIN, entry.entry_id) in device.identifiers
    )
    assert device.sw_version == "2.0.2"

    updated = deepcopy(STATUS)
    updated["firmware_version"] = "2.1.0"
    updated["blocklist"]["last_ok"] = False
    coordinator.client.status = AsyncMock(return_value=updated)
    await coordinator.async_refresh()
    assert _entity_state(hass, entry, "sensor", "blocklist_update").state == "error"
    assert dr.async_get(hass).async_get(device.id).sw_version == "2.1.0"


async def test_sip_registration_device_class(hass, entry, api_mock):
    """Expose SIP registration as a problem sensor."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    sip = _entity_state(hass, entry, "binary_sensor", "sip_registration")
    assert sip.attributes["device_class"] == "problem"


@pytest.mark.parametrize(
    ("token_set", "token_ok", "expected"),
    [
        (False, None, "on"),
        (None, False, "on"),
        (True, None, "unknown"),
        (None, True, "unknown"),
        (True, True, "off"),
    ],
)
async def test_account_partial_status(
    hass, entry, api_mock, token_set, token_ok, expected
):
    """Distinguish definite account problems from incomplete status."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    status = deepcopy(STATUS)
    status["phoneblock"] = {"token_set": token_set, "token_ok": token_ok}
    entry.runtime_data.client.status = AsyncMock(return_value=status)
    await entry.runtime_data.async_refresh()
    assert _entity_state(hass, entry, "binary_sensor", "account").state == expected


async def test_blocklist_timestamp_precision_and_overflow(hass, entry, api_mock):
    """Round timestamps down to a minute and reject out-of-range values."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    before = _entity_state(hass, entry, "sensor", "last_blocklist_check").state
    status = deepcopy(STATUS)
    status["time"]["epoch_s"] += 1
    coordinator.client.status = AsyncMock(return_value=status)
    await coordinator.async_refresh()
    assert _entity_state(hass, entry, "sensor", "last_blocklist_check").state == before
    status["time"]["epoch_s"] = 10**30
    await coordinator.async_refresh()
    assert (
        _entity_state(hass, entry, "sensor", "last_blocklist_check").state == "unknown"
    )


@pytest.mark.parametrize(
    "status",
    [
        {},
        {
            "sip": [],
            "phoneblock": "bad",
            "blocklist": 1,
            "time": [],
            "firmware_version": 1,
        },
        {
            "sip": {"registered": 1},
            "phoneblock": {"token_set": "yes", "token_ok": 0},
            "blocklist": {
                "ever_ran": 1,
                "last_ok": "yes",
                "community_size": True,
                "personal_size": "18",
                "last_ago_s": -1,
            },
            "time": {"valid": True, "epoch_s": 1796489473},
            "firmware_version": None,
        },
        {
            **STATUS,
            "time": {"valid": False, "epoch_s": 1796489473},
            "blocklist": {**STATUS["blocklist"], "last_ago_s": -1},
        },
    ],
)
async def test_invalid_status_fields(hass, entry, api_mock, status):
    """Treat absent or invalid fields as unknown without rejecting the poll."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    entry.runtime_data.client.status = AsyncMock(return_value=status)
    await entry.runtime_data.async_refresh()
    assert (
        _entity_state(hass, entry, "sensor", "last_blocklist_check").state == "unknown"
    )
    if "sip" not in status or status["sip"] != STATUS["sip"]:
        for key in (
            "community_blocklist",
            "personal_blocklist",
        ):
            assert _entity_state(hass, entry, "sensor", key).state == "unknown"
        for key in ("sip_registration", "account"):
            assert _entity_state(hass, entry, "binary_sensor", key).state == "unknown"


async def test_repairs_after_delay_and_unload(hass, entry, api_mock):
    """Create issues after two minutes of bad polls, keep them on failure, clear."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    clock = [1000.0]
    coordinator._clock = lambda: clock[0]
    registry = ir.async_get(hass)
    bad = deepcopy(STATUS)
    bad["sip"]["registered"] = False
    bad["phoneblock"]["token_ok"] = False
    coordinator.client.status = AsyncMock(return_value=bad)

    def issue(key):
        return registry.async_get_issue(DOMAIN, f"{key}_{entry.entry_id}")

    await coordinator.async_refresh()
    clock[0] += 5
    await coordinator.async_refresh()
    assert issue("sip_not_registered") is None
    assert issue("account_problem") is None
    clock[0] += 60
    coordinator.client.status.side_effect = PhoneBlockError("cannot_connect")
    await coordinator.async_refresh()
    assert issue("sip_not_registered") is None
    coordinator.client.status.side_effect = None
    clock[0] += 60
    await coordinator.async_refresh()
    sip_issue = issue("sip_not_registered")
    assert sip_issue is not None
    assert sip_issue.translation_placeholders == {"name": entry.title}
    assert issue("account_problem") is not None
    assert _entity_state(hass, entry, "binary_sensor", "sip_registration").state == "on"
    assert _entity_state(hass, entry, "binary_sensor", "account").state == "on"

    coordinator.client.status.side_effect = PhoneBlockError("cannot_connect")
    await coordinator.async_refresh()
    assert issue("sip_not_registered") is not None
    coordinator.client.status.side_effect = None
    coordinator.client.status.return_value = STATUS
    await coordinator.async_refresh()
    assert issue("sip_not_registered") is None
    assert issue("account_problem") is None
    coordinator.client.status.return_value = bad
    await coordinator.async_refresh()
    clock[0] += 120
    await coordinator.async_refresh()
    assert issue("sip_not_registered") is not None
    assert issue("account_problem") is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert issue("sip_not_registered") is None
    assert issue("account_problem") is None


async def test_repairs_unknown_restarts_delay(hass, entry, api_mock):
    """Unknown values restart the delay without clearing issues."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    clock = [1000.0]
    coordinator._clock = lambda: clock[0]
    registry = ir.async_get(hass)
    bad = deepcopy(STATUS)
    bad["sip"]["registered"] = False
    bad["phoneblock"]["token_set"] = False
    coordinator.client.status = AsyncMock(side_effect=[bad, {}, bad, bad, {}])
    for _ in range(3):
        await coordinator.async_refresh()
        clock[0] += 100
    for key in ("sip_not_registered", "account_problem"):
        assert registry.async_get_issue(DOMAIN, f"{key}_{entry.entry_id}") is None
    clock[0] += 30
    await coordinator.async_refresh()
    clock[0] += 100
    await coordinator.async_refresh()
    for key in ("sip_not_registered", "account_problem"):
        assert registry.async_get_issue(DOMAIN, f"{key}_{entry.entry_id}") is not None


async def test_concurrent_status_fetches_are_ordered(hass, entry):
    """Prevent a slow older response from overwriting newer action status."""
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    client = SimpleNamespace(calls=AsyncMock(), status=AsyncMock())
    coordinator = PhoneBlockCoordinator(hass, entry, client)

    async def calls(limit):
        assert limit in {1, 100, 200}
        return {"total": 0, "calls": []}

    async def status():
        if client.status.await_count == 1:
            first_started.set()
            await release_first.wait()
            return {"phoneblock": {"token_set": False}}
        return STATUS

    client.calls.side_effect = calls
    client.status.side_effect = status
    first = asyncio.create_task(coordinator._async_update_data())
    second = None
    try:
        await asyncio.wait_for(first_started.wait(), 2)
        coordinator.invalidate_status()
        second = asyncio.create_task(coordinator._async_update_data())
        await asyncio.sleep(0)
        assert client.calls.await_count == 2
        assert client.status.await_count == 1
        release_first.set()
        first_data, second_data = await asyncio.wait_for(
            asyncio.gather(first, second), 2
        )
        assert first_data["phoneblock"]["token_set"] is False
        assert second_data["phoneblock"]["token_set"] is True
        assert coordinator._status["phoneblock"]["token_set"] is True
    finally:
        release_first.set()
        for task in (first, second):
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


async def test_concurrent_refreshes_fetch_calls_in_order(hass, entry):
    """Do not publish an older call list after a post-action refresh."""
    started = asyncio.Event()
    release = asyncio.Event()
    client = SimpleNamespace(calls=AsyncMock(), status=AsyncMock(return_value=STATUS))
    coordinator = PhoneBlockCoordinator(hass, entry, client)
    published = []

    async def calls(limit):
        if client.calls.await_count == 1:
            started.set()
            await release.wait()
            return {"total": 1, "calls": [{"number": "111", "seq": 1}]}
        if client.calls.await_count == 2:
            return {"total": 1, "calls": [{"number": "111", "seq": 1}]}
        if limit == 1:
            return {"total": 2, "calls": [{"number": "222", "seq": 2}]}
        return {
            "total": 2,
            "calls": [{"number": "222", "seq": 2}, {"number": "111", "seq": 1}],
        }

    async def refresh():
        result = await coordinator._async_update_data()
        published.append(result["calls"][0]["number"])

    client.calls.side_effect = calls
    first = asyncio.create_task(refresh())
    second = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        coordinator.invalidate_status()
        second = asyncio.create_task(refresh())
        await asyncio.sleep(0)
        assert client.calls.await_count == 1
        release.set()
        await asyncio.wait_for(asyncio.gather(first, second), 2)
        assert published == ["111", "222"]
    finally:
        release.set()
        for task in (first, second):
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


async def test_service_entry_validation(hass, entry, api_mock):
    """Reject an explicitly selected device that is not active."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN,
            "report_spam",
            {"number": "+491234", "device_id": "missing"},
            blocking=True,
        )
    assert caught.value.translation_key == "entry_not_found"


async def test_service_loaded_entries(hass, entry, api_mock):
    """Resolve services by device and require a device when two are loaded."""
    second = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        unique_id="second.test",
        data={"kind": "device", "host": "second.test"},
    )
    api_mock.get("http://second.test/api/status", json=STATUS)
    api_mock.get("http://second.test/api/calls?limit=1", json={"total": 0, "calls": []})
    api_mock.get(
        "http://second.test/api/calls?limit=200", json={"total": 0, "calls": []}
    )
    api_mock.get(
        "http://second.test/api/calls?limit=200", json={"total": 0, "calls": []}
    )
    api_mock.post("http://second.test/api/rate", json={"ok": True})
    api_mock.post("http://second.test/api/whitelist", json={"ok": True})
    api_mock.post(f"{BASE}/api/rate", json={"ok": True})
    api_mock.post(f"{BASE}/api/whitelist", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN, "report_spam", {"number": "+491234"}, blocking=True
        )
    assert caught.value.translation_key == "entry_required"
    first_device = dr.async_entries_for_config_entry(
        dr.async_get(hass), entry.entry_id
    )[0]
    second_device = dr.async_entries_for_config_entry(
        dr.async_get(hass), second.entry_id
    )[0]
    await hass.services.async_call(
        DOMAIN,
        "report_spam",
        {"number": "+491234", "device_id": first_device.id},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "add_to_whitelist",
        {"number": "+491235", "device_id": second_device.id},
        blocking=True,
    )
    assert any(str(call[1]) == f"{BASE}/api/rate" for call in api_mock.mock_calls)
    assert any(
        str(call[1]) == "http://second.test/api/whitelist"
        for call in api_mock.mock_calls
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_unload(second.entry_id)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN, "report_spam", {"number": "+491234"}, blocking=True
        )
    assert caught.value.translation_key == "entry_required"


@pytest.mark.parametrize(
    "service,path",
    [("report_spam", "/api/rate"), ("add_to_whitelist", "/api/whitelist")],
)
@pytest.mark.parametrize(
    "status,code,key",
    [
        (400, "invalid_number", "invalid_number"),
        (400, "invalid_rating", "invalid_rating"),
        (409, "is_contact", "is_contact"),
        (409, "no_token", "no_token"),
        (502, "rate_failed", "rate_failed"),
        (401, "ignored", "access_protection"),
    ],
)
async def test_service_error_mapping(
    hass, entry, api_mock, service, path, status, code, key
):
    """Preserve API error codes as translated service exceptions."""
    api_mock.post(f"{BASE}{path}", status=status, json={"ok": False, "code": code})
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises((HomeAssistantError, ServiceValidationError)) as caught:
        await hass.services.async_call(
            DOMAIN, service, {"number": "+491234"}, blocking=True
        )
    assert caught.value.translation_key == key


async def test_app_port_resolved_on_reload(hass, aioclient_mock):
    """Reloading reads the Supervisor port again."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="PhoneBlock",
        unique_id="abc_phoneblock_dongle",
        data={"kind": "app", "slug": "abc_phoneblock_dongle"},
    )
    entry.add_to_hass(hass)
    for port in (12345, 12346):
        aioclient_mock.get(f"http://127.0.0.1:{port}/api/status", json=STATUS)
        aioclient_mock.get(
            f"http://127.0.0.1:{port}/api/calls?limit=1",
            json={"total": 0, "calls": []},
        )
        aioclient_mock.get(
            f"http://127.0.0.1:{port}/api/calls?limit=200",
            json={"total": 0, "calls": []},
        )
        aioclient_mock.get(
            f"http://127.0.0.1:{port}/api/calls?limit=200",
            json={"total": 0, "calls": []},
        )
    client = SimpleNamespace(
        addons=SimpleNamespace(
            addon_info=AsyncMock(
                side_effect=[
                    SimpleNamespace(ingress_port=12345),
                    SimpleNamespace(ingress_port=12346),
                ]
            )
        )
    )
    with patch(
        "custom_components.phoneblock.supervisor.get_supervisor_client",
        return_value=client,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert await hass.config_entries.async_reload(entry.entry_id)
    assert client.addons.addon_info.await_count == 2
    assert any(
        "127.0.0.1:12346/api/calls" in str(call) for call in aioclient_mock.mock_calls
    )


def test_card():
    """Exercise card action rules and confirmation without a JavaScript build."""
    subprocess.run(["node", "tests/test_card.cjs"], check=True)


def _blocklist_status(**blocklist):
    status = deepcopy(STATUS)
    status["blocklist"].update(blocklist)
    return status


async def _refresh(coordinator, status):
    coordinator.client.status = AsyncMock(return_value=status)
    await coordinator.async_refresh()


async def test_blocklist_running_and_error_parsing(hass, entry, api_mock):
    """Parse running and a stripped, capped last_error."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    assert coordinator.data["blocklist"]["running"] is None
    assert coordinator.data["blocklist"]["last_error"] is None
    text = "boom " + "x" * 80
    await _refresh(coordinator, _blocklist_status(running=True, last_error=f"  {text}"))
    assert coordinator.data["blocklist"]["running"] is True
    assert coordinator.data["blocklist"]["last_error"] == text[:64]
    for bad in ("", "   ", 5, None):
        await _refresh(coordinator, _blocklist_status(running="yes", last_error=bad))
        assert coordinator.data["blocklist"]["running"] is None
        assert coordinator.data["blocklist"]["last_error"] is None


async def test_blocklist_success_persists_across_reload(hass, entry, api_mock):
    """Keep the last observed success across a reload and never move it back."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    expected = datetime.fromtimestamp((1796489473 - 55978) // 60 * 60, UTC)
    assert entry.runtime_data.last_blocklist_success == expected
    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = entry.runtime_data
    assert coordinator.last_blocklist_success == expected
    state = _entity_state(hass, entry, "sensor", "blocklist_update")
    assert datetime.fromisoformat(state.attributes["last_success"]) == expected
    await _refresh(coordinator, _blocklist_status(last_ago_s=100000))
    assert coordinator.last_blocklist_success == expected
    for kwargs in ({"last_ok": False}, {"running": True}, {"ever_ran": False}):
        await _refresh(coordinator, _blocklist_status(last_ago_s=10, **kwargs))
        assert coordinator.last_blocklist_success == expected
    await _refresh(coordinator, _blocklist_status(last_ago_s=10))
    assert coordinator.last_blocklist_success > expected


async def test_blocklist_unknown_until_success_observed(hass, entry, aioclient_mock):
    """Start unknown and ignore an unreadable stored value."""
    status = _blocklist_status(ever_ran=False, last_ok=False, last_ago_s=-1)
    aioclient_mock.get(f"{BASE}/api/status", json=status)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 0, "calls": []})
    aioclient_mock.get(f"{BASE}/api/calls?limit=200", json={"total": 0, "calls": []})
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.blocklist").async_save(
        {"last_success": "garbage"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.last_blocklist_success is None
    state = _entity_state(hass, entry, "sensor", "blocklist_update")
    assert state.state == "unknown"
    assert "last_error" not in state.attributes
    assert state.attributes["last_success"] is None
    assert "last_attempt" not in state.attributes
    await _refresh(entry.runtime_data, _blocklist_status(last_ok=False, running=True))
    assert _entity_state(hass, entry, "sensor", "blocklist_update").state == "error"


@pytest.mark.parametrize(
    ("blocklist", "age", "expected"),
    [
        ({"running": True, "last_ok": False}, 1, "error"),
        ({"running": True}, 10**6, "outdated"),
        ({"running": True}, 1, "current"),
        ({"last_ok": False}, 1, "error"),
        ({"last_ok": False}, 10**6, "error"),
        ({"ever_ran": False, "last_ok": False}, 1, "current"),
        ({"ever_ran": None, "last_ok": False}, 10**6, "outdated"),
        ({}, 3600, "current"),
        ({}, 26 * 3600, "current"),
        ({}, 26 * 3600 + 1, "outdated"),
    ],
)
async def test_blocklist_status_states(hass, entry, api_mock, blocklist, age, expected):
    """Derive every state in order and check the staleness boundary."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    now = datetime.fromtimestamp(1796489473, UTC)
    coordinator.last_blocklist_success = now - timedelta(seconds=age)
    with patch(
        "custom_components.phoneblock.coordinator.dt_util.utcnow", return_value=now
    ):
        await _refresh(coordinator, _blocklist_status(last_ago_s=10**9, **blocklist))
    state = _entity_state(hass, entry, "sensor", "blocklist_update")
    assert state.state == expected
    assert state.attributes["options"] == ["current", "outdated", "error"]
    assert state.attributes["device_class"] == "enum"


async def test_blocklist_status_attributes_and_category(hass, entry, api_mock):
    """Expose error text and times on a diagnostic sensor."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await _refresh(
        entry.runtime_data, _blocklist_status(last_ok=False, last_error="no route")
    )
    state = _entity_state(hass, entry, "sensor", "blocklist_update")
    assert state.state == "error"
    assert state.attributes["last_error"] == "no route"
    expected = datetime.fromtimestamp((1796489473 - 55978) // 60 * 60, UTC)
    assert state.attributes["last_success"] == expected.isoformat()
    assert "last_attempt" not in state.attributes
    registry = er.async_get(hass)
    assert registry.async_get(state.entity_id).entity_category == "diagnostic"
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["blocklist"]["last_error"] == "**REDACTED**"
    assert diagnostics["blocklist"]["state"] == "error"


def test_blocklist_icons_use_translation_keys():
    """Only reference entities and states that exist in the translations."""
    base = Path("custom_components/phoneblock")
    icons = json.loads((base / "icons.json").read_text())["entity"]["sensor"]
    names = json.loads((base / "strings.json").read_text())["entity"]["sensor"]
    assert set(icons) <= set(names)
    assert set(icons["blocklist_update"]["state"]) == set(
        names["blocklist_update"]["state"]
    )
    for language, name, states in (
        ("en", "Blocklist update", ["Current", "Outdated", "Error"]),
        ("de", "Blocklisten-Aktualisierung", ["Aktuell", "Veraltet", "Fehler"]),
    ):
        translations = json.loads(
            (base / "translations" / f"{language}.json").read_text()
        )
        translated = translations["entity"]["sensor"]["blocklist_update"]
        assert translated["name"] == name
        assert list(translated["state"].values()) == states
        assert "blocklist_update" not in translations["entity"]["binary_sensor"]
    german = json.loads((base / "translations" / "de.json").read_text())
    attributes = german["entity"]["sensor"]["blocklist_update"]["state_attributes"]
    assert attributes["last_success"]["name"] == "Letzte erfolgreiche Aktualisierung"


async def _subscribe(hass, hass_ws_client, **fields):
    """Subscribe to the card data and return the client and first message."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "phoneblock/calls/subscribe", **fields})
    result = await client.receive_json()
    assert result["success"], result
    event = await client.receive_json()
    return client, event["event"]


async def _next(client):
    return (await asyncio.wait_for(client.receive_json(), 2))["event"]


async def _assert_no_message(client):
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(client.receive_json(), 0.1)


async def test_card_subscription_payload(hass, entry, api_mock, hass_ws_client):
    """Send the card data without a device when only one PhoneBlock exists."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    _client, data = await _subscribe(hass, hass_ws_client)
    assert data == {
        "available": True,
        "device_id": dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )[0].id,
        "calls": [],
        "fetched_at": entry.runtime_data.data["fetched_at"],
        "token_set": True,
        "phonebook_available": False,
    }


@pytest.mark.parametrize("available", [True, False, None])
async def test_phonebook_available(
    hass, entry, aioclient_mock, hass_ws_client, available
):
    """Expose phonebook availability, defaulting to false."""
    status = deepcopy(STATUS)
    if available is None:
        status.pop("phonebook")
    else:
        status["phonebook"]["available"] = available
    aioclient_mock.get(f"{BASE}/api/status", json=status)
    for limit in (1, 200):
        aioclient_mock.get(
            f"{BASE}/api/calls?limit={limit}", json={"total": 0, "calls": []}
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    _, data = await _subscribe(hass, hass_ws_client)
    assert data["phonebook_available"] is (available is True)


async def test_contact_client(hass, aioclient_mock):
    """Send phonebook requests with paired book fields and preserve errors."""
    client = PhoneBlockClient(async_get_clientsession(hass), BASE, is_app=False)
    aioclient_mock.get(f"{BASE}/api/phonebooks", json={"ok": True, "phonebooks": []})
    aioclient_mock.post(f"{BASE}/api/phonebook/add", json={"ok": True})
    assert (await client.phonebooks())["phonebooks"] == []
    await client.add_contact("+49123", "Alice", "mobile", True, "0", "Home")
    assert aioclient_mock.mock_calls[-1][2] == {
        "number": "+49123",
        "name": "Alice",
        "type": "mobile",
        "vip": "1",
        "phonebook_id": "0",
        "phonebook_name": "Home",
    }
    error_base = "http://phoneblock-error.test"
    aioclient_mock.post(
        f"{error_base}/api/phonebook/add",
        status=502,
        json={"ok": False, "code": "tr064"},
    )
    error_client = PhoneBlockClient(
        async_get_clientsession(hass), error_base, is_app=False
    )
    with pytest.raises(PhoneBlockError, match="tr064"):
        await error_client.add_contact("123", "A", "home", False)
    assert aioclient_mock.mock_calls[-1][2] == {
        "number": "123",
        "name": "A",
        "type": "home",
        "vip": "0",
    }


@pytest.mark.parametrize("book_id", [None, "0"])
async def test_add_contact_service(hass, entry, api_mock, book_id):
    """Look up explicitly selected books and refresh after adding a contact."""
    api_mock.get(
        f"{BASE}/api/phonebooks",
        json={"ok": True, "phonebooks": [{"id": 0, "name": "Home", "writable": True}]},
    )
    api_mock.post(f"{BASE}/api/phonebook/add", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    coordinator.client.calls = AsyncMock(return_value={"total": 0, "calls": []})
    await hass.services.async_call(
        DOMAIN,
        "add_contact",
        {
            "number": "123",
            "name": "Alice",
            **({"phonebook_id": book_id} if book_id else {}),
        },
        blocking=True,
    )
    assert coordinator.client.calls.await_args_list == [call(1), call(200)]
    assert coordinator._status_generation == 1
    request = next(
        c for c in api_mock.mock_calls if str(c[1]) == f"{BASE}/api/phonebook/add"
    )
    assert request[2] == {
        "number": "123",
        "name": "Alice",
        "type": "home",
        "vip": "0",
        **({"phonebook_id": "0", "phonebook_name": "Home"} if book_id else {}),
    }
    assert sum(str(c[1]) == f"{BASE}/api/phonebooks" for c in api_mock.mock_calls) == (
        book_id is not None
    )


@pytest.mark.parametrize(
    "code",
    [
        "invalid",
        "invalid_name",
        "invalid_number",
        "invalid_type",
        "no_fritzbox",
        "no_phonebook",
        "not_writable",
        "phonebook_moved",
        "tr064",
        "oom",
    ],
)
async def test_add_contact_service_errors(hass, entry, api_mock, code):
    """Translate contact errors into the appropriate exception class."""
    api_mock.post(
        f"{BASE}/api/phonebook/add", status=409, json={"ok": False, "code": code}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    error_class = (
        HomeAssistantError if code in {"tr064", "oom"} else ServiceValidationError
    )
    with pytest.raises(error_class) as caught:
        await hass.services.async_call(
            DOMAIN, "add_contact", {"number": "123", "name": "A"}, blocking=True
        )
    assert caught.value.translation_key == code


@pytest.mark.parametrize(
    "book,code",
    [
        (None, "invalid"),
        ({"id": 0, "name": "Online", "writable": False}, "not_writable"),
    ],
)
async def test_contact_book_lookup_errors(hass, entry, api_mock, book, code):
    """Reject missing and read-only explicit phonebook selections."""
    api_mock.get(
        f"{BASE}/api/phonebooks",
        json={"ok": True, "phonebooks": [book] if book else []},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN,
            "add_contact",
            {"number": "123", "name": "A", "phonebook_id": "0"},
            blocking=True,
        )
    assert caught.value.translation_key == code


@pytest.mark.parametrize("command", ["phoneblock/phonebooks", "phoneblock/contact/add"])
async def test_contact_websocket(hass, entry, api_mock, hass_ws_client, command):
    """Return contact command results, dongle errors and missing-entry errors."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    coordinator.client.phonebooks = AsyncMock(
        return_value={"ok": True, "phonebooks": []}
    )
    coordinator.client.add_contact = AsyncMock()
    client = await hass_ws_client(hass)
    fields = {"number": "123", "name": "A"} if command.endswith("/add") else {}
    await client.send_json_auto_id({"type": command, **fields})
    result = await client.receive_json()
    assert result["success"]
    assert result["result"] == ({} if fields else {"ok": True, "phonebooks": []})
    method = coordinator.client.add_contact if fields else coordinator.client.phonebooks
    method.side_effect = PhoneBlockError("tr064")
    await client.send_json_auto_id({"type": command, **fields})
    result = await client.receive_json()
    assert result["error"]["code"] == "tr064"
    await client.send_json_auto_id({"type": command, "device_id": "missing", **fields})
    result = await client.receive_json()
    assert result["error"]["code"] == "entry_not_found"


async def test_card_subscription_by_device(hass, entry, api_mock, hass_ws_client):
    """Pick the entry from the device, and reject unknown devices."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    _client, data = await _subscribe(hass, hass_ws_client, device_id=device.id)
    assert data["device_id"] == device.id
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "phoneblock/calls/subscribe", "device_id": "missing"}
    )
    result = await client.receive_json()
    assert not result["success"]
    assert result["error"]["code"] == "not_found"


@pytest.mark.parametrize("registered_device", [True, False])
async def test_card_subscription_during_setup_retry(
    hass, entry, api_mock, hass_ws_client, registered_device
):
    """Keep the subscription through a failed first setup and recovery."""
    device = None
    if registered_device:
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}
        )
    with patch(
        "custom_components.phoneblock.api.PhoneBlockClient.status",
        side_effect=PhoneBlockError("cannot_connect"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    fields = {"device_id": device.id} if device else {}
    client, data = await _subscribe(hass, hass_ws_client, **fields)
    assert data == {
        "available": False,
        "device_id": device.id if device else None,
    }
    entry.async_cancel_retry_setup()
    await entry.async_setup_locked(hass)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    data = await _next(client)
    assert data["available"] is True
    assert (
        data["device_id"]
        == dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
    )


async def test_card_subscription_prefers_loaded_entry(
    hass, entry, api_mock, hass_ws_client
):
    """Prefer the only loaded entry, even when another entry is retrying."""
    second = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "device", "host": "second.test"},
        unique_id="second.test",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    second.add_to_hass(hass)
    api_mock.get("http://second.test/api/calls?limit=1", json={"total": 0, "calls": []})
    with patch(
        "custom_components.phoneblock.api.PhoneBlockClient.status",
        side_effect=PhoneBlockError("cannot_connect"),
    ):
        assert not await hass.config_entries.async_setup(second.entry_id)
    assert second.state is config_entries.ConfigEntryState.SETUP_RETRY
    _client, data = await _subscribe(hass, hass_ws_client)
    assert (
        data["device_id"]
        == dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
    )


@pytest.mark.parametrize("with_device", [False, True])
async def test_card_subscription_when_second_entry_loads(
    hass, entry, api_mock, hass_ws_client, with_device
):
    """Only implicit subscriptions are invalidated when another entry loads."""
    second = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "device", "host": "second.test"},
        unique_id="second.test",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    second.add_to_hass(hass)
    api_mock.get("http://second.test/api/status", json=STATUS)
    api_mock.get("http://second.test/api/calls?limit=1", json={"total": 0, "calls": []})
    api_mock.get(
        "http://second.test/api/calls?limit=200", json={"total": 0, "calls": []}
    )
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    fields = {"device_id": device.id} if with_device else {}
    client, _ = await _subscribe(hass, hass_ws_client, **fields)

    assert await hass.config_entries.async_setup(second.entry_id)
    if with_device:
        await _assert_no_message(client)
    else:
        assert await _next(client) == {"error": "device_required"}
        await hass.config_entries.async_unload(second.entry_id)
        await _assert_no_message(client)


async def test_card_subscription_removed_entry(hass, entry, api_mock, hass_ws_client):
    """Invalidate the implicit selection even if the entry is removed."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    client, _ = await _subscribe(hass, hass_ws_client)
    await hass.config_entries.async_remove(entry.entry_id)
    assert (await _next(client))["available"] is False
    assert await _next(client) == {"error": "device_required"}
    await _assert_no_message(client)


async def test_card_subscription_added_entry_while_retrying(
    hass, entry, api_mock, hass_ws_client
):
    """Recheck the selection when a second entry is added."""
    with patch(
        "custom_components.phoneblock.api.PhoneBlockClient.status",
        side_effect=PhoneBlockError("cannot_connect"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    client, _ = await _subscribe(hass, hass_ws_client)
    second = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "device", "host": "second.test"},
        unique_id="second.test",
    )
    with patch.object(hass.config_entries, "async_setup", return_value=False):
        await hass.config_entries.async_add(second)
    assert await _next(client) == {"error": "device_required"}
    await _assert_no_message(client)


async def test_card_subscription_reload_with_retrying_entry(
    hass, entry, api_mock, hass_ws_client
):
    """Do not invalidate a reload even if another entry is retrying."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    second = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "device", "host": "second.test"},
        unique_id="second.test",
    )
    second.add_to_hass(hass)
    with patch(
        "custom_components.phoneblock.api.PhoneBlockClient.status",
        side_effect=PhoneBlockError("cannot_connect"),
    ):
        assert not await hass.config_entries.async_setup(second.entry_id)
    client, _ = await _subscribe(hass, hass_ws_client)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await _next(client))["available"] is False
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert (await _next(client))["available"] is True
    await _assert_no_message(client)


async def test_card_subscription_unsubscribe_removes_entry_listener(
    hass, entry, api_mock, hass_ws_client
):
    """Remove both dispatcher listeners on websocket unsubscribe."""
    from homeassistant.helpers.dispatcher import DATA_DISPATCHER

    from custom_components.phoneblock.websocket import calls_signal

    assert await hass.config_entries.async_setup(entry.entry_id)
    listeners = hass.data[DATA_DISPATCHER][config_entries.SIGNAL_CONFIG_ENTRY_CHANGED]
    before = len(listeners)
    calls_listeners = hass.data[DATA_DISPATCHER][calls_signal(entry.entry_id)]
    calls_before = len(calls_listeners)
    client, _ = await _subscribe(hass, hass_ws_client)
    assert len(listeners) == before + 1
    assert len(calls_listeners) == calls_before + 1
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": 1})
    assert (await client.receive_json())["success"]
    assert len(listeners) == before
    assert len(calls_listeners) == calls_before


async def test_card_subscription_needs_device_for_two(
    hass, entry, api_mock, hass_ws_client
):
    """Ask for a device when more than one PhoneBlock is set up."""
    from custom_components.phoneblock.websocket import async_register

    second = MockConfigEntry(
        domain=DOMAIN,
        data={"kind": "device", "host": "second.test"},
        unique_id="second.test",
    )
    api_mock.get("http://second.test/api/status", json=STATUS)
    api_mock.get("http://second.test/api/calls?limit=1", json={"total": 0, "calls": []})
    api_mock.get(
        "http://second.test/api/calls?limit=200", json={"total": 0, "calls": []}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    client = await hass_ws_client(hass)
    async_register(hass)
    await client.send_json_auto_id({"type": "phoneblock/calls/subscribe"})
    result = await client.receive_json()
    assert not result["success"]
    assert result["error"]["code"] == "device_required"


async def test_card_subscription_updates_and_reload(
    hass, entry, aioclient_mock, hass_ws_client
):
    """Send new calls, mark unloads unavailable, and survive a reload."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=1", json={"total": 1, "calls": [{"seq": 5}]}
    )
    aioclient_mock.get(
        f"{BASE}/api/calls?limit=200",
        json={"total": 1, "calls": [{"seq": 5, "number": "123"}]},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    client, data = await _subscribe(hass, hass_ws_client)
    assert [row["number"] for row in data["calls"]] == ["123"]
    coordinator = entry.runtime_data
    rows = [{"seq": 6, "number": "456"}, {"seq": 5, "number": "123"}]
    coordinator.client.calls = AsyncMock(
        side_effect=[
            {"total": 2, "calls": rows[:1]},
            {"total": 2, "calls": rows},
        ]
    )
    await coordinator.async_refresh()
    event = await _next(client)
    assert [row["number"] for row in event["calls"]] == ["456", "123"]

    assert await hass.config_entries.async_unload(entry.entry_id)
    event = await _next(client)
    assert event == {"available": False, "device_id": data["device_id"]}
    assert await hass.config_entries.async_setup(entry.entry_id)
    event = await _next(client)
    assert event["available"] is True
    await _assert_no_message(client)
