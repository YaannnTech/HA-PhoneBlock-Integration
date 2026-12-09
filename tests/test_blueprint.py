"""Run the call notification blueprint against fake states and services."""

import asyncio
import shutil
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

BLUEPRINT = (
    Path(__file__).parent.parent
    / "blueprints"
    / "automation"
    / "phoneblock"
    / "call_notification.yaml"
)
SENSOR = "sensor.phoneblock_last_call"


async def _settle():
    """Let the automation run without waiting for its open button wait."""
    for _ in range(20):
        await asyncio.sleep(0)


def _call(seq, assessment="unknown", number="+4930765432", blocked=False, display=""):
    return {
        "seq": seq,
        "number": number,
        "display_number": "+49 30 765432",
        "display": display,
        "assessment": assessment,
        "blocked": blocked,
        "device_id": "device1",
        "device_class": "timestamp",
    }


@pytest.fixture
async def setup(hass):
    """Install the blueprint, a Companion phone and mocked actions."""
    target = Path(hass.config.path("blueprints/automation/phoneblock"))
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy(BLUEPRINT, target / BLUEPRINT.name)
    phone_entry = MockConfigEntry(domain="mobile_app")
    phone_entry.add_to_hass(hass)
    phone = dr.async_get(hass).async_get_or_create(
        config_entry_id=phone_entry.entry_id,
        identifiers={("mobile_app", "phone1")},
        name="Test Phone",
    )
    hass.states.async_set(SENSOR, "2026-12-05T12:00:00+00:00", _call(1))
    notify = async_mock_service(hass, "notify", "mobile_app_test_phone")
    other = async_mock_service(hass, "notify", "pushover")
    spam = async_mock_service(hass, "phoneblock", "report_spam")
    whitelist = async_mock_service(hass, "phoneblock", "add_to_whitelist")

    async def start(**inputs):
        config = {
            "automation": {
                "use_blueprint": {
                    "path": "phoneblock/call_notification.yaml",
                    "input": {
                        "last_call_sensor": SENSOR,
                        "notify_device": phone.id,
                        **inputs,
                    },
                }
            }
        }
        assert await async_setup_component(hass, "automation", config)
        await hass.async_block_till_done()

    return start, notify, other, spam, whitelist


async def _new_call(hass, seq, **kwargs):
    hass.states.async_set(
        SENSOR, f"2026-12-05T12:{seq:02d}:00+00:00", _call(seq, **kwargs)
    )
    await _settle()


async def _press(hass, action):
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await _settle()


async def test_spam_button_reports_number(hass, setup):
    """Notify about an unknown caller and rate it on a button press."""
    start, notify, _, spam, whitelist = setup
    await start()
    await _new_call(hass, 2)
    assert len(notify) == 1
    data = notify[0].data
    assert data["message"] == "+49 30 765432: Unknown caller"
    assert data["data"]["actions"] == [
        {"action": "PHONEBLOCK_SPAM_device1_2", "title": "Spam"}
    ]
    assert data["data"]["tag"] == "phoneblock_call_device1_2"
    url = "https://phoneblock.net/phoneblock/nums/%2B4930765432"
    assert data["data"]["clickAction"] == url
    assert data["data"]["url"] == url
    await _press(hass, "PHONEBLOCK_SPAM_device1_1")
    assert spam == []
    await _press(hass, "PHONEBLOCK_SPAM_device1_2")
    assert len(spam) == 1
    assert spam[0].data == {"number": "+4930765432", "device_id": "device1"}
    assert whitelist == []
    assert notify[-1].data["message"] == "+49 30 765432 reported as spam."


async def test_test_mode_sends_nothing(hass, setup):
    """Only confirm in test mode."""
    start, notify, _, spam, _ = setup
    await start(test_mode=True)
    await _new_call(hass, 2)
    await _press(hass, "PHONEBLOCK_SPAM_device1_2")
    assert spam == []
    assert notify[-1].data["title"] == "PhoneBlock: Test mode"


async def test_blocked_call_offers_whitelist_when_selected(hass, setup):
    """Blocked calls notify only with the all option and offer Whitelist."""
    start, notify, _, _, whitelist = setup
    await start(calls="all")
    await _new_call(hass, 2, assessment="spam_list", blocked=True)
    assert notify[0].data["title"] == "PhoneBlock: Call blocked"
    assert notify[0].data["message"] == "+49 30 765432: Blocked (community blocklist)"
    assert notify[0].data["data"]["actions"][0]["title"] == "Whitelist"
    await _press(hass, "PHONEBLOCK_WHITELIST_device1_2")
    assert len(whitelist) == 1
    assert whitelist[0].data == {
        "number": "+4930765432",
        "device_id": "device1",
    }


async def test_filters_and_no_button_for_anonymous(hass, setup):
    """Skip blocked and legitimate calls by default; no button for anonymous."""
    start, notify, _, _, _ = setup
    await start()
    await _new_call(hass, 2, assessment="spam_list", blocked=True)
    await _new_call(hass, 3, assessment="legitimate")
    assert notify == []
    await _new_call(hass, 4, number="anonymous")
    assert len(notify) == 1
    assert notify[0].data["message"] == "No caller ID: Unknown caller"
    assert "actions" not in notify[0].data["data"]
    assert "clickAction" not in notify[0].data["data"]


async def test_rejected_call_without_caller_id_skipped_by_default(hass, setup):
    """A rejected call without caller ID counts as blocked."""
    start, notify, _, _, _ = setup
    await start()
    await _new_call(hass, 2, assessment="anonymous", number="", blocked=True)
    assert notify == []


async def test_rejected_call_without_caller_id_texts(hass, setup):
    """With every call selected, a rejected call has its own texts."""
    start, notify, _, _, _ = setup
    await start(calls="all")
    await _new_call(hass, 2, assessment="anonymous", number="", blocked=True)
    assert notify[0].data["title"] == "PhoneBlock: Call rejected"
    assert notify[0].data["message"] == "No caller ID: Rejected (no caller ID)"
    assert "actions" not in notify[0].data["data"]
    # A display name from the network does not replace the withheld number.
    await _new_call(
        hass, 3, assessment="anonymous", number="", blocked=True, display="Anonymous"
    )
    assert notify[1].data["message"] == "No caller ID: Rejected (no caller ID)"


async def test_same_call_and_restart_do_not_notify(hass, setup):
    """Attribute refreshes of the same call and restored states stay silent."""
    start, notify, _, _, _ = setup
    await start()
    hass.states.async_set(SENSOR, "2026-12-05T12:00:00+00:00", {**_call(1), "x": 1})
    hass.states.async_set(SENSOR, "unavailable", {})
    hass.states.async_set(SENSOR, "2026-12-05T12:05:00+00:00", _call(5))
    await _settle()
    assert notify == []


async def test_other_notify_action_without_phone(hass, setup):
    """Send the message to another service without buttons."""
    start, notify, other, _, _ = setup
    await start(notify_device="", other_notify_action="notify.pushover")
    await _new_call(hass, 2)
    assert notify == []
    assert other[0].data == {
        "title": "PhoneBlock: Call",
        "message": "+49 30 765432: Unknown caller",
    }


async def test_first_call_after_empty_list_and_contacts(hass, setup):
    """Notify for the first call ever; no Spam button for contacts."""
    start, notify, _, _, _ = setup
    hass.states.async_set(SENSOR, "unknown", {})
    await start()
    await _new_call(hass, 1)
    assert len(notify) == 1
    await _new_call(hass, 2, display="Erika Mustermann")
    assert notify[1].data["message"] == "Erika Mustermann: Unknown caller"
    assert "actions" not in notify[1].data["data"]
    await _new_call(hass, 3, display="SPAM: Werbung")
    assert notify[2].data["data"]["actions"][0]["title"] == "Spam"


async def test_dashboard_path_wins_over_number_page(hass, setup):
    """A set dashboard path is opened instead of the phoneblock.net page."""
    start, notify, _, _, _ = setup
    await start(dashboard_path="/dashboard-phoneblock/calls")
    await _new_call(hass, 2)
    assert notify[0].data["data"]["clickAction"] == "/dashboard-phoneblock/calls"
    assert notify[0].data["data"]["url"] == "/dashboard-phoneblock/calls"
