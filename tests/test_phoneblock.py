"""Tests for PhoneBlock flows, polling, and services."""

import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.phoneblock.config_flow import normalize_host
from custom_components.phoneblock.const import DOMAIN
from tests.conftest import BASE, STATUS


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
            result["flow_id"], {"host": "phoneblock.test"}
        )
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(result["result"].entry_id)
    assert result["type"] == "create_entry"
    assert result["data"]["host"].startswith("phoneblock.test")


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, "access_protection"), (500, "unknown")],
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


@pytest.mark.parametrize("host", ["http://example.test", "user@host", "host/path"])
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
    assert result["reason"] == "app_not_found"


async def test_app_access_protection(hass, aioclient_mock):
    """Explain how to disable access protection on a 401."""
    aioclient_mock.get("http://127.0.0.1:12345/api/status", status=401)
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
    assert result["reason"] == "access_protection"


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
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(result["result"].entry_id)
    assert result["type"] == "create_entry"
    assert result["data"] == {"kind": "app", "slug": "abc_phoneblock_dongle"}


async def test_calls_sensor(hass, entry, aioclient_mock):
    """Expose the total and trim private call data to 20 rows."""
    rows = [
        {"number": str(i), "assessment": "unknown", "epoch_s": 1, "secret": "x"}
        for i in range(25)
    ]
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(f"{BASE}/api/calls?limit=20", json={"total": 25, "calls": rows})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.phoneblock_calls")
    assert state.state == "25"
    assert len(state.attributes["calls"]) == 20
    assert "secret" not in state.attributes["calls"][0]
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.data["total"] == 25
    from custom_components.phoneblock.sensor import CallsSensor

    assert "calls" in CallsSensor(coordinator, entry)._unrecorded_attributes


@pytest.mark.parametrize(
    "service,path", [("report_spam", "/api/rate"), ("mark_not_spam", "/api/whitelist")]
)
async def test_service_success(hass, entry, api_mock, service, path):
    """Send the correct form and refresh after each successful action."""
    api_mock.post(f"{BASE}{path}", json={"ok": True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    with patch.object(
        coordinator, "async_request_refresh", new_callable=AsyncMock
    ) as refresh:
        await hass.services.async_call(
            DOMAIN, service, {"number": "+491234"}, blocking=True
        )
    refresh.assert_awaited_once()
    request = next(
        call for call in api_mock.mock_calls if str(call[1]) == f"{BASE}{path}"
    )
    assert request[0] == "POST"
    assert request[2] == (
        {"number": "+491234", "rating": "B_MISSED"}
        if service == "report_spam"
        else {"number": "+491234"}
    )


async def test_service_entry_validation(hass, entry, api_mock):
    """Reject an explicitly selected entry that is not active."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN,
            "report_spam",
            {"number": "+491234", "config_entry_id": "missing"},
            blocking=True,
        )
    assert caught.value.translation_key == "entry_not_found"


@pytest.mark.parametrize(
    "service,path", [("report_spam", "/api/rate"), ("mark_not_spam", "/api/whitelist")]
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
            f"http://127.0.0.1:{port}/api/calls?limit=20",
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
