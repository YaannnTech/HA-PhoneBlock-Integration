# Changelog

## 0.2.0 (unreleased)

- Adds entity icons, including state-dependent icons for problem sensors (#9).
- Changes SIP registration to a problem sensor: `off` means registered and
  `on` means not registered. Automations using its state must be updated.
- Adds persistent all-time call counters computed from the call list and
  diagnostic session counters from the PhoneBlock web UI.
- Adds a Last call sensor for automations and redacted diagnostics.
- Adds SIP, account and blocklist status entities and firmware version
  information.
- Replaces the Blocklist update binary sensor with a diagnostic sensor showing
  Current, Outdated or Error and the last error, success and attempt as
  attributes. Automations using the binary sensor must be updated.
- Hides the Calls sensor by default; its calls attribute still feeds the card.
- Adds Repairs warnings for persistent SIP registration and account problems.
- Reads the dongle status every 60 seconds instead of every 10 minutes.
- Ships the PhoneBlock icon for the integration and device pages.
- Capitalizes the card labels Unknown, Legitimate and No calls yet, in English
  and German.
- Adds a call notification blueprint with Spam and Whitelist buttons for the
  Companion app. Tapping the notification opens a chosen dashboard or the
  number's page on phoneblock.net.

## 0.1.0 (unreleased)

- Adds a local PhoneBlock call sensor and bundled dashboard card.
- Adds spam reporting and personal whitelist services.
- Supports the Home Assistant app and network dongles.
- Displays dongle-style call verdicts, names, numbers and local times.
- Adds a confirmation dialog and a card test mode for rating actions.
- Polls every 60 seconds and checks for changes before fetching the full list.
  Also fetches the full list at startup, after rating actions, when the newest
  call has no sequence number, and every 15 minutes.
- Adds the card options `visible_rows`, `hide_title`, `title` and `test_mode`.
- Adds a visual card editor.
- Formats numbers internationally where possible.
- Shows status symbols for contacts, spam and unknown verdicts.
