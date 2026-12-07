# Changelog

## 0.2.0 (unreleased)

- Renames `mark_not_spam` to `add_to_whitelist`.
- Renames the Blocklist update attribute `last_update` to `last_success`.
- Adds a device name field to both setup paths and uses names in entity IDs.
- Selects PhoneBlock devices by device ID in services, the card, and the
  notification blueprint.
- Renames sensor entity keys for a consistent scheme and automatically
  migrates existing entities, keeping their entity IDs and history.
- Adds entity icons, including state-dependent icons for problem sensors (#9).
- Shows SIP registration as a problem sensor: OK when registered, Problem
  when not.
- Adds persistent all-time call counters computed from the call list and
  diagnostic session counters from the PhoneBlock web UI.
- Adds a Last call sensor for automations and redacted diagnostics.
- Adds SIP, account and blocklist status entities and firmware version
  information.
- Shows Blocklist update as Current, Outdated (no successful update for more
  than 26 hours) or Error, with the last successful update and any error as
  attributes.
- The card gets the recent calls directly from the integration instead of a
  Calls sensor, which is removed. The card's `entity` option is replaced by an
  optional `device` option.
- Adds Repairs warnings for persistent SIP registration and account problems.
- Adds Reconfigure: A new host for a network device, or finding the app again.
- Defaults a network device name to `PhoneBlock` instead of `PhoneBlock
  (host)`, so the host no longer appears in entity IDs.
- The actions' PhoneBlock device field picks a device from a list instead of
  asking for its ID.
- Translates the access protection error while polling.
- The card keeps its styles in its own shadow root and shows a preview in the
  card picker.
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
