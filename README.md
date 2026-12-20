<img src="custom_components/phoneblock/brand/icon.png" alt="PhoneBlock logo" width="96" align="right">

# PhoneBlock Integration for Home Assistant

A Home Assistant integration with a dashboard card for PhoneBlock, whether it
runs on a dongle, as the PhoneBlock Home Assistant app, in Docker or on Linux.
It shows your calls in Home Assistant and lets you mark them as Spam or add
them to the Whitelist.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/dashboard-light.png">
  <img src="docs/dashboard-dark.png" alt="PhoneBlock dashboard view" width="768">
</picture>

Shown here: A dashboard view with the card next to the counters and status
entities (the phone numbers in the picture are made up).

<details>
<summary>YAML of this view in English</summary>

To use it, edit a dashboard, add a view, choose `Edit in YAML` in the three
dots menu of the view settings, and replace the content. The entity IDs are the
ones a new setup gets; check yours under Settings > Devices & services.

```yaml
type: sections
title: PhoneBlock
path: phoneblock
max_columns: 4
sections:
  - type: grid
    cards:
      - type: heading
        heading: Recent calls
        icon: mdi:phone-log
      - type: custom:phoneblock-calls-card
        hide_title: true
        max_rows: 50
        visible_rows: 10
  - type: grid
    cards:
      - type: heading
        heading: Statistics (all time)
        icon: mdi:counter
      - type: tile
        entity: sensor.phoneblock_calls_all_time
        name: Calls
      - type: tile
        entity: sensor.phoneblock_blocked_all_time
        name: Blocked
        color: red
      - type: tile
        entity: sensor.phoneblock_legitimate_all_time
        name: Legitimate
        color: green
      - type: tile
        entity: sensor.phoneblock_errors_all_time
        name: Errors
        color: orange
      - type: heading
        heading: Since restart
        icon: mdi:restart
      - type: tile
        entity: sensor.phoneblock_calls_session
        name: Calls
      - type: tile
        entity: sensor.phoneblock_blocked_session
        name: Blocked
        color: red
      - type: tile
        entity: sensor.phoneblock_legitimate_session
        name: Legitimate
        color: green
      - type: tile
        entity: sensor.phoneblock_errors_session
        name: Errors
        color: orange
      - type: heading
        heading: Status
        icon: mdi:information-outline
      - type: tile
        entity: binary_sensor.phoneblock_sip_registration
        name: SIP registration
      - type: tile
        entity: binary_sensor.phoneblock_account
        name: Account
      - type: tile
        entity: sensor.phoneblock_last_call
        name: Last call
      - type: tile
        entity: sensor.phoneblock_blocklist_update
        name: Blocklist update
      - type: heading
        heading: Blocklists
        icon: mdi:playlist-remove
      - type: tile
        entity: sensor.phoneblock_community_blocklist
        name: Community
      - type: tile
        entity: sensor.phoneblock_personal_blocklist
        name: Personal
      - type: tile
        entity: sensor.phoneblock_last_blocklist_check
        name: Last check
```

</details>

<details>
<summary>YAML of this view in German</summary>

The same view with German headings and names. The entity IDs are the same in
every language.

```yaml
type: sections
title: PhoneBlock
path: phoneblock
max_columns: 4
sections:
  - type: grid
    cards:
      - type: heading
        heading: Letzte Anrufe
        icon: mdi:phone-log
      - type: custom:phoneblock-calls-card
        hide_title: true
        max_rows: 50
        visible_rows: 10
  - type: grid
    cards:
      - type: heading
        heading: Statistik (gesamt)
        icon: mdi:counter
      - type: tile
        entity: sensor.phoneblock_calls_all_time
        name: Anrufe
      - type: tile
        entity: sensor.phoneblock_blocked_all_time
        name: Blockiert
        color: red
      - type: tile
        entity: sensor.phoneblock_legitimate_all_time
        name: Legitim
        color: green
      - type: tile
        entity: sensor.phoneblock_errors_all_time
        name: Fehler
        color: orange
      - type: heading
        heading: Seit Neustart
        icon: mdi:restart
      - type: tile
        entity: sensor.phoneblock_calls_session
        name: Anrufe
      - type: tile
        entity: sensor.phoneblock_blocked_session
        name: Blockiert
        color: red
      - type: tile
        entity: sensor.phoneblock_legitimate_session
        name: Legitim
        color: green
      - type: tile
        entity: sensor.phoneblock_errors_session
        name: Fehler
        color: orange
      - type: heading
        heading: Status
        icon: mdi:information-outline
      - type: tile
        entity: binary_sensor.phoneblock_sip_registration
        name: SIP-Anmeldung
      - type: tile
        entity: binary_sensor.phoneblock_account
        name: Konto
      - type: tile
        entity: sensor.phoneblock_last_call
        name: Letzter Anruf
      - type: tile
        entity: sensor.phoneblock_blocklist_update
        name: Listen-Update
      - type: heading
        heading: Blocklisten
        icon: mdi:playlist-remove
      - type: tile
        entity: sensor.phoneblock_community_blocklist
        name: Community
      - type: tile
        entity: sensor.phoneblock_personal_blocklist
        name: Persönlich
      - type: tile
        entity: sensor.phoneblock_last_blocklist_check
        name: Letzte Prüfung
```

</details>

## Contents

**Overview:** [Background](#background) |
[Why a card?](#why-a-card-next-to-the-phoneblock-web-ui) |
[How the pieces fit together](#how-the-pieces-fit-together) |
[What it does](#what-it-does) | [Requirements](#requirements)

**Setup:** [Getting started](#getting-started)

**Reference:** [Entities](#entities) | [The card](#the-card) |
[Actions](#actions) | [Notification blueprint](#notification-blueprint) |
[Diagnostics](#diagnostics) | [Repairs](#repairs) |
[Troubleshooting](#troubleshooting) | [Security](#security) |
[License](#license)

## Background

[PhoneBlock](https://phoneblock.net) by
[Bernhard Haumacher](https://github.com/haumacher) is a community-driven spam
call blocker. It registers as a SIP phone on a Fritz!Box or other SIP router
and catches spam calls before your phone rings. It runs on various platforms,
such as the ESP32-based [PhoneBlock dongle][dongle] or the
[PhoneBlock Home Assistant app][ha-app].

This integration and its card work with all of them.

## Why a card next to the PhoneBlock web UI?

The PhoneBlock web UI is an admin interface that shows all settings. On a
dongle, in Docker or on Linux it has its own address and can be protected by a
sign-in. In the Home
Assistant app, it opens from the sidebar for Home Assistant admins only.
Household members who only want to see who called rarely open it, or cannot.

In many homes, Home Assistant is the central interface for the whole house.
Its dashboards run on a tablet on the wall or in the Home Assistant app on a
mobile phone, and each household member can have their own account, often
without admin rights. The card shows the recent calls where they already look.
With one tap and a confirmation, they can mark a call as Spam or add it to the
Whitelist, without access to the PhoneBlock settings. The calls are also available
in Home Assistant for automations, for example notifications.

The idea came from PhoneBlock issue [#844][issue-844].

## How the pieces fit together

Three separate pieces are involved. If you are new to Home Assistant, this is
the part that is easy to mix up:

- **PhoneBlock** blocks the spam calls. It runs on a [dongle][dongle], a small
  device on your network, or as the [PhoneBlock Home Assistant app][ha-app], a
  program that Home Assistant runs for you (apps were formerly called add-ons).
  It also runs in a Docker container or as a program on Linux. You need one of
  them.
- **This integration** connects Home Assistant to PhoneBlock and creates the
  sensors. It comes from this repository.
- **The card** shows the recent calls on a dashboard, with Spam and Whitelist
  buttons. It is included in this integration; there is nothing extra to
  install.

PhoneBlock does the blocking on its own. The integration and the card only show
what PhoneBlock did and let you rate calls from Home Assistant.

## What it does

**The card**, on your dashboards:

- Shows the recent calls with name or verdict, time and number.
- Offers Spam and Whitelist buttons with a confirmation dialog.
- Adds a caller without a name to the Fritz!Box phonebook with `+ Contact`.

**The integration**, in Home Assistant:

- Provides a Last call sensor for automations.
- Keeps all-time call counters running. PhoneBlock keeps its own counters only
  in memory, so every restart, update or power cut sets them back to zero. The
  integration stores its totals in Home Assistant and keeps counting across
  PhoneBlock and Home Assistant restarts. Session counters, like the ones in the
  PhoneBlock web UI, are there too. See [Call counters](#call-counters).
- Shows the SIP registration, account and blocklist status, and raises Repairs
  warnings for SIP and account problems.
- Offers Spam, Whitelist and Add contact actions for scripts and automations.
- Offers a diagnostics download without numbers, names or addresses.
- Connects only to PhoneBlock on your network and does not contact
  phoneblock.net directly.

**PhoneBlock** itself still does the blocking. Spam and Whitelist ratings from
Home Assistant reach it the same way as ratings in its web UI.

## Requirements

- Home Assistant 2025.1.4 or newer.
- The [PhoneBlock Home Assistant app][ha-app] (2.0.2.2 or newer), or a
  PhoneBlock on the network (a [dongle][dongle], Docker or Linux) with access
  protection turned off.
- A PhoneBlock account linked in the PhoneBlock web UI, for the Spam and
  Whitelist actions.
- For `+ Contact` and the Add contact action: The Fritz!Box set up through the
  Fritz!Box path of the SIP wizard in the PhoneBlock web UI, and for the app
  version 2.0.2.4 or newer.

## Getting started

### 1. Download the integration

[![Open in the Marketplace][market-badge]][market]

This button opens this repository in the Marketplace of your Home Assistant
(called HACS before Home Assistant 2026.11). Download it there. Downloading
only copies the files into Home Assistant; nothing is connected yet.

Without the button: In the Marketplace, add
`YaannnTech/HA-PhoneBlock-Integration` as a custom repository with the
`Integration` category, then download PhoneBlock Integration.

Without the Marketplace: Copy `custom_components/phoneblock` into
`config/custom_components/phoneblock`.

### 2. Restart Home Assistant

Home Assistant loads new integrations only when it starts. Restart it, for
example from Settings > System.

### 3. Add the integration

[![Add PhoneBlock to Home Assistant][setup-badge]][setup]

This button starts the setup, which connects the integration to your
PhoneBlock. Without the button: Go to Settings > Devices & services >
Add integration and select `PhoneBlock`.

Choose `Home Assistant app` to find the app automatically. For a dongle, a
Docker container or Linux, choose `Device on the network` and enter the
`Host or IP address, optionally with port` of its web UI. Afterwards, a
PhoneBlock device with its sensors appears under Settings > Devices & services.

If the device gets a new address later, choose `Reconfigure` in the
integration's menu (three dots) and enter it there. For the app,
`Reconfigure` finds the app again, for example after it was reinstalled. The
entities, their history and the all-time counters stay.

### 4. Add the card to a dashboard

Open a dashboard, edit it, add a card and search for `PhoneBlock Recent Calls`.
The visual editor shows all options. See [The card](#the-card) for details.

### 5. Optional: Import the notification blueprint

[![Import the blueprint][blueprint-badge]][blueprint]

This button imports a ready-made automation that sends a notification after a
call PhoneBlock let through. See [Notification blueprint](#notification-blueprint).

## Entities

All entities belong to one PhoneBlock device. Status values that are mainly
useful for troubleshooting are in its Diagnostic section. The entities have
icons that reflect their purpose and, for some entities, their state.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/device-light.png">
  <img src="docs/device-dark.png" alt="PhoneBlock device entities" width="768">
</picture>

| Entity | Type | Meaning |
| --- | --- | --- |
| Calls (all time) | Sensor | Counted calls, excluding test calls. |
| Blocked (all time) | Sensor | Counted calls blocked by PhoneBlock: Spam and rejected calls without caller ID. |
| Legitimate (all time) | Sensor | Unblocked calls, excluding errors and tests. |
| Errors (all time) | Sensor | Counted calls with an error assessment. |
| Calls (session) | Diagnostic sensor | Calls since last restart or reset. |
| Blocked (session) | Diagnostic sensor | Blocked since last restart or reset. |
| Legitimate (session) | Diagnostic sensor | Legitimate since last restart or reset. |
| Errors (session) | Diagnostic sensor | Errors since last restart or reset. |
| Last call | Timestamp sensor | Newest call time and details for automations. |
| Community blocklist | Diagnostic sensor | Number of entries in the community blocklist. |
| Personal blocklist | Diagnostic sensor | Number of entries in the personal blocklist. |
| Last blocklist check | Diagnostic timestamp sensor | Time of the last blocklist sync attempt. |
| Blocklist update | Diagnostic sensor | Current, Outdated or Error, with the last successful update time and any error as attributes. |
| SIP registration | Problem binary sensor | OK when registered; Problem when not registered. |
| Account | Diagnostic problem binary sensor | OK when an account is linked and accepted; Problem when not. |

### Blocklist update

PhoneBlock syncs the blocklist once a day. The Blocklist update sensor shows
Error when the last attempt failed, Outdated when the last known success is
more than 26 hours old, and Current when it is no older than 26 hours. It is
unknown if no success is known and no failure is reported. The `last_success`
attribute holds the time of the last successful update (`None` when none is
known). The `last_error` attribute is only present while the last attempt
failed and holds its error message. The time of the last attempt is the Last
blocklist check sensor. A running sync does not change this logic.

Limits: PhoneBlock does not report the age of the list. The integration only
knows successes it saw while polling, and remembers the newest one across Home
Assistant restarts. After a PhoneBlock restart, PhoneBlock forgets its last
sync until the next daily run. Without a stored success, the status stays
unknown until the integration sees a success or a failed attempt.

### Last call

The Last call sensor holds the time of the newest call. Its attributes describe
the call and can be used in automations:

| Attribute | Meaning |
| --- | --- |
| `seq` | Sequence number of the call in PhoneBlock. |
| `number` | Raw number from PhoneBlock, for the Spam and Whitelist actions. |
| `display_number` | Number in international format where possible. |
| `display` | Caller display text from the router, for example a contact name. |
| `assessment` | Verdict of PhoneBlock, for example `spam_list`. |
| `blocked` | `true` if the call was blocked as spam. |
| `device_id` | Device registry ID used to select this PhoneBlock for actions. |

The sensor updates within 60 seconds of a call. Its attributes are kept in the
Home Assistant history.

### Call counters

PhoneBlock keeps its call counters only in memory: Every restart, update or
power cut sets the counters in its web UI back to zero. The integration keeps
its own all-time counters in Home Assistant, so the totals keep growing.

The integration has two sets of counters. All-time counters come from the call
list and count each call once. They survive PhoneBlock and Home Assistant
restarts. At first use, they start with the calls PhoneBlock still lists:
Up to 200, or 50 on ESP32 dongles with 4 MB flash. Older calls are no longer
listed and are not included. From then on, every listed call is counted. Calls
are missed if they are not listed (for example contacts, when the web UI is set
not to list known callers), are cleared from the list before Home Assistant
fetches it, or are pushed out of the list while Home Assistant is offline.

Session counters are the same four counters shown in the PhoneBlock web UI.
They count since PhoneBlock last restarted or since "reset all counters"
in the web UI, so they differ from the all-time numbers. In both sets, as in
the web UI, legitimate includes unknown callers but not blocked calls or errors.

A Statistic card can show the calls blocked this week:

```yaml
type: statistic
entity: sensor.phoneblock_blocked_all_time
period:
  calendar:
    period: week
stat_type: change
```

## The card

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/card-light.png">
  <img src="docs/card-dark.png" alt="PhoneBlock Recent Calls card" width="480">
</picture>

Add `PhoneBlock Recent Calls` from the card picker and configure it with the
visual editor, or add it manually with YAML:

```yaml
type: custom:phoneblock-calls-card
max_rows: 10
visible_rows: 5
hide_title: false
title: PhoneBlock
test_mode: false
```

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `device` | Device | Unset | PhoneBlock device; leave unset when only one is set up. |
| `title` | String | `PhoneBlock: Recent Calls` | Card title. |
| `hide_title` | Boolean | `false` | Hide the title when true. |
| `max_rows` | Integer | `10` | Maximum number of calls displayed. |
| `visible_rows` | Integer | Unset | Rows shown before scrolling. |
| `test_mode` | Boolean | `false` | Try dialogs without sending actions. |

The default title is localized, for example `PhoneBlock: Letzte Anrufe` in German.

The card needs no entity. It gets the recent calls directly from the
integration over Home Assistant's own connection to the browser, and updates
when the call list changes. With more than one PhoneBlock, choose a device in
the card to select it explicitly. Otherwise, the card uses the only loaded
PhoneBlock or asks for a device if it cannot choose one. When a PhoneBlock is
added or removed later, it chooses again the same way.

Each row shows the caller name when available or PhoneBlock's verdict, with
the time and number below. A status symbol in front marks contacts (check),
spam verdicts (red cross), rejected calls without caller ID (grey cross) and
unknown callers (question mark); other rows have none. Numbers use international formatting when possible, using PhoneBlock's
dial prefix or the Home Assistant country as a fallback.

A call without caller ID shows `Rejected` (`Abgewiesen` in German) in a
neutral color with a grey cross, and the grey text `no caller ID` instead of
a number. The card shows the grey text for an empty number and for the words
`anonymous`, `withheld`, `restricted`, `private`, `unavailable` and `unknown`,
whatever the verdict. Such rows never link and never show a button. The
`Rejected` verdict (assessment `anonymous`) needs dongle firmware with the
suppressed-number announcement (PhoneBlock pull request
haumacher/phoneblock#854). Older firmware stores the word as the number, so
the card shows the grey text with the usual verdict.

Eligible dialable numbers link to their public PhoneBlock page. Internal codes
and known contacts are not linked, so contacts are not sent to phoneblock.net
by a click; name-pattern matches are linked even when a name is shown.

When rating actions are available, spam rows can show `Whitelist`, and unknown,
suspect, or error rows can show `Spam`. Contact rows never show `Spam`; they show
`Whitelist` only when their verdict is spam.
Selecting an action opens a confirmation dialog with `Cancel` focused by default.

With the Fritz!Box set up in the SIP wizard, rows without a name show
`+ Contact` when their verdict is unknown, suspect, error or spam (not a name
pattern match). The dialog asks for the name, the number type and VIP; it asks
for the phonebook only when PhoneBlock has none stored or the stored one cannot
be used. The contact stays in the Fritz!Box. For a number rated as spam,
PhoneBlock also moves it onto your PhoneBlock whitelist when a token is set, so
it is no longer blocked; the dialog warns about this. The app needs version
2.0.2.4 or newer.

With `test_mode: true`, the card exercises the dialogs without sending an
action. Dates and times follow the Home Assistant profile settings,
with two-digit date and time components. Today and yesterday use localized labels.

## Actions

The `phoneblock.report_spam` and `phoneblock.add_to_whitelist` services accept a
required `number` and an optional `device_id`. In the action editor, the
`PhoneBlock device` field picks the device from a list; leave it empty when only
one PhoneBlock is set up. The card's buttons send the number as
PhoneBlock reported it; a service call sends the number it is given.

`phoneblock.add_contact` takes `number` and `name`, and optional `device_id`,
`type`, `vip` and `phonebook_id`. It uses the stored phonebook unless an ID is
provided. The Fritz!Box must be configured in the SIP wizard; the app needs
version 2.0.2.4 or newer. With a PhoneBlock token, adding a spam-rated number
also adds it to the PhoneBlock whitelist.

Each setup path asks for a device name. It is shown on the card and in device
pickers; the default is `PhoneBlock`, or the lowest unused `PhoneBlock N`.
Custom names are shown exactly as entered, apart from surrounding whitespace.
Entity IDs always start with a single `phoneblock_`, followed by the name
without a leading "PhoneBlock": `PhoneBlock` gives
`sensor.phoneblock_calls_all_time`, `Keller` or `PhoneBlock Keller` gives
`sensor.phoneblock_keller_calls_all_time`. Existing entities keep their IDs.

Example script with a number field:

```yaml
report_phoneblock_spam:
  alias: Report a caller to PhoneBlock
  fields:
    number:
      name: Number
      required: true
      selector:
        text:
  sequence:
    - action: phoneblock.report_spam
      data:
        number: "{{ number }}"
  mode: single
```

## Notification blueprint

The blueprint creates an automation from a short form. After a call, it sends a
notification such as `+49 30 765432: Unknown caller`.

- With the Home Assistant Companion app, the notification has a `Spam` button
  for unknown, suspect and error calls, or a `Whitelist` button for blocked
  calls. Pressing it rates the number like the card does. Anonymous calls and
  contacts get no `Spam` button.
- A call without caller ID shows `No caller ID` instead of the number. When
  PhoneBlock rejected it with its announcement, the title is
  `PhoneBlock: Call rejected` and the text `Rejected (no caller ID)`. Such a
  call counts as blocked, so only `Every call, including blocked ones` sends it.
- Other notification actions, for example `notify.pushover`, get the same
  message without buttons.

| Field | Meaning |
| --- | --- |
| Last call sensor | The PhoneBlock Last call sensor. |
| Calls to notify about | Unknown, suspect or error calls let through (default), all let through, or all. |
| Phone with the Companion app | Gets the notification with the button. |
| Other notification action | Optional, gets the message without buttons. |
| Dashboard path | Optional, the view a tap opens, for example `/dashboard-phoneblock/calls`. Default: The number's page on phoneblock.net. |
| Buttons active for | How long a button press is handled, 2 hours by default. |
| Test mode | Button presses only confirm and do not rate the number. |

The integration polls every 60 seconds and shows only the newest listed call,
so a notification can come up to a minute late, and when several calls arrive
between two polls, only the newest one gets a notification. The texts are in
English.

## Diagnostics

Use `Download diagnostics` on the PhoneBlock device page, or in the menu of the
entry under Settings > Devices & services > PhoneBlock. The file contains the
status, the counters and the number of calls per verdict. Numbers, names,
addresses and URLs are removed.

## Repairs

Home Assistant raises a warning if SIP registration or the PhoneBlock account
has a problem in successful status polls for at least two minutes. The warning
clears on recovery and names the affected entry.

## Troubleshooting

- `Turn off access protection in the PhoneBlock web UI.` The sign-in
  protection of PhoneBlock is on; turn it off in its web UI.
- `Update the PhoneBlock app to 2.0.2.2 or newer.` Update the app.
- `The PhoneBlock app was not found.` Check that it is installed and available
  through the Supervisor.
- `The dongle refused the network client.` The device returned HTTP 403.
- `Cannot connect to PhoneBlock.` Check the device connection.
- `Cannot connect to PhoneBlock or the Supervisor.` Check Supervisor access.
- The device has a new address. Choose `Reconfigure` in the integration's
  menu and enter it.
- The card shows an old version. Reload the integration and browser page.

## Security

The integration calls the local PhoneBlock API, not phoneblock.net. With
access protection turned off, PhoneBlock accepts local API requests from
clients that can reach it, including rating requests. Restrict network access
to trusted devices and Home Assistant access to trusted users.

Software on the Home Assistant host can call the app's four local API endpoints
without Ingress authentication. The newest call's details are attributes of
the Last call sensor, readable by Home Assistant users who can read the sensor,
and kept in its history. The recent call list goes to any logged-in Home
Assistant user whose dashboard shows the card; it is not stored.

## License

This repository is licensed under the MIT License. See [LICENSE](LICENSE).
PhoneBlock firmware is GPL-3.0, and no firmware code is included in this
repository. The icon in `custom_components/phoneblock/brand` is the PhoneBlock
app icon from the [PhoneBlock repository](https://github.com/haumacher/phoneblock).

[ha-app]: https://yaannntech.github.io/HA-Apps/phoneblock_dongle/
[dongle]: https://phoneblock.net/phoneblock/dongle
[issue-844]: https://github.com/haumacher/phoneblock/issues/844
[market]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=YaannnTech&repository=HA-PhoneBlock-Integration&category=integration
[market-badge]: https://my.home-assistant.io/badges/marketplace_repository.svg
[setup]: https://my.home-assistant.io/redirect/config_flow_start/?domain=phoneblock
[blueprint]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FYaannnTech%2FHA-PhoneBlock-Integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fphoneblock%2Fcall_notification.yaml
[blueprint-badge]: https://my.home-assistant.io/badges/blueprint_import.svg
[setup-badge]: https://my.home-assistant.io/badges/config_flow_start.svg
