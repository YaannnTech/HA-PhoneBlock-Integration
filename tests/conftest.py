"""Fixtures for PhoneBlock integration tests."""

from unittest.mock import patch

import pytest
from aiohttp.resolver import ThreadedResolver
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.phoneblock.const import DOMAIN

BASE = "http://phoneblock.test"
STATUS = {
    "phoneblock": {"token_set": True},
    "phonebook": {"available": False},
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Allow the custom integration to load in tests."""


@pytest.fixture(autouse=True)
def isolate_http_server():
    """Keep the Home Assistant test instance from opening network sockets."""
    with (
        patch(
            "homeassistant.helpers.aiohttp_client.AsyncResolver",
            ThreadedResolver,
            create=True,
        ),
        patch("homeassistant.components.http.HomeAssistantHTTP.start"),
    ):
        yield


@pytest.fixture
def entry(hass):
    """Create a network device entry."""
    config = MockConfigEntry(
        domain=DOMAIN,
        title="PhoneBlock",
        unique_id="phoneblock.test",
        data={"kind": "device", "host": "phoneblock.test"},
    )
    config.add_to_hass(hass)
    return config


@pytest.fixture
def api_mock(aioclient_mock):
    """Provide status and calls responses."""
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    aioclient_mock.get(f"{BASE}/api/calls?limit=1", json={"total": 0, "calls": []})
    calls_url = f"{BASE}/api/calls?limit=100"
    aioclient_mock.get(calls_url, json={"total": 0, "calls": []})
    return aioclient_mock
