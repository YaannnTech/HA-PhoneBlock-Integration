# PhoneBlock for Home Assistant

This custom integration displays recent calls from a PhoneBlock dongle or
the PhoneBlock Home Assistant app. The bundled card can report spam and
mark a blocked number as not spam.

## Requirements

- Home Assistant 2025.1.4 or newer.
- Tested with Home Assistant 2025.1.4 and 2026.10.4.
- Also tested live with Home Assistant 2026.11.3 and the PhoneBlock app 2.0.2.2.
- The PhoneBlock Home Assistant app 2.0.2.2 or newer, or a network dongle
  with access protection disabled in its web UI.
- A PhoneBlock account linked on the dongle for rating actions.

## Installation and setup

1. Add `YaannnTech/HA-PhoneBlock-Integration` as an integration custom
   repository in HACS, then install PhoneBlock and restart Home Assistant.
2. Add the PhoneBlock integration in Settings > Devices & services.
3. Select the Home Assistant app or enter the dongle host and optional port.
   The integration obtains the app port from the Supervisor on each setup.

After setup, select Settings > Devices & services > PhoneBlock > Configure
to set **Number of calls** from 5 to 100 (default: 20). Changing it reloads
the integration entry. The sensor fetches and exposes at most that many
recent calls.

## Recent calls card

Add the card from the card picker ("PhoneBlock Recent Calls") and set it
up in the visual editor, or add a manual card and replace the example
entity ID:

```yaml
type: custom:phoneblock-calls-card
entity: sensor.phoneblock_calls
max_rows: 10
visible_rows: 5
hide_title: false
title: PhoneBlock
test_mode: false
```

`entity` is required. `max_rows` is a positive integer limiting rendered
calls (default: 10), up to the number exposed by the sensor. `visible_rows`
is an optional positive integer that sizes the scrolling area to the first
rows' rendered heights. Omit it to display rows without a scroll area.
`hide_title` defaults to `false`; set it to `true` to hide the heading.
`title` overrides the heading text. Set `test_mode: true` to try the
confirmation dialog without sending a rating. Confirming or cancelling
shows a test-mode notification. Rating buttons still require a linked
PhoneBlock account.

The sensor exposes the total number of listed calls and up to the configured
number of recent calls. Call details are excluded from the Home Assistant
recorder.
Where possible, numbers are shown in international format using the dongle's
country prefix or the Home Assistant country as a fallback, and actions use
the number as the dongle reported it. Each row shows the contact name when
available, or a colored verdict otherwise, followed by the time and formatted
number on a second line. A green check marks a contact, a red cross marks
a spam verdict, and an orange question mark marks an unknown verdict. The
action button appears where available; there are no verdict badges. Dates and
times follow the user's Home Assistant profile format and time zone settings, with
two-digit days, months, hours and minutes (for example, "01.12. 05:15"). Recent
calls use today or yesterday; other dates omit the year when it is the current
year.

## Actions

The `phoneblock.report_spam` and `phoneblock.mark_not_spam` services accept
`number` and an optional `config_entry_id`. The entry ID is required if
there is not exactly one active entry. Marking a number as not spam adds it
to the personal whitelist and replaces a previous personal spam rating.
The card asks for confirmation in a dialog, with Cancel focused by default.

## Security

The integration only contacts the local dongle or app API. A network
dongle with access protection disabled accepts local API requests from
clients that can reach it, including rating requests. Restrict access to
trusted networks and Home Assistant users. For the app, software on the
Home Assistant host can call the four documented local API endpoints
without Ingress authentication. Call details are visible to Home Assistant
users who can read the sensor.

## Roadmap

- Status sensors and events.
- Diagnostics and additional device information.
- Call counters as long-term statistics (the dongle resets its counters on restart).
