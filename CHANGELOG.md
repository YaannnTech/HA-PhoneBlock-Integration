# Changelog

## 0.1.0 (unreleased)

- Adds a local PhoneBlock call sensor and bundled dashboard card.
- Adds spam reporting and personal whitelist services.
- Supports the Home Assistant app and network dongles.
- Displays dongle-style call verdicts, names, numbers and local times.
- Adds a confirmation dialog and a card test mode for rating actions.
- Polls the dongle every 60 seconds with a small change check and fetches the
  full list only after new calls and every 15 minutes.
- Adds the card options `visible_rows`, `hide_title`, `title` and `test_mode`.
- Adds a visual card editor.
- Formats numbers internationally where possible.
- Shows status symbols for contacts, spam and unknown verdicts.
