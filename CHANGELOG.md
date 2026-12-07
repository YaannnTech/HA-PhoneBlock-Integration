# Changelog

## 0.2.0 (2026-12-07)

First public release.

- Supports the PhoneBlock Home Assistant app and PhoneBlock dongles on the
  network. Each setup asks for a device name; entity IDs start with one
  `phoneblock_` followed by the name.
- Bundled recent calls card with dongle-style verdicts, names, numbers and
  local times, Spam and Whitelist buttons with a confirmation dialog, a test
  mode and a visual editor. Checked numbers link to their public PhoneBlock
  page; contacts and internal codes are not linked.
- Adds the actions `phoneblock.report_spam` and `phoneblock.add_to_whitelist`.
- Adds all-time call counters computed from the call list, kept across
  restarts, and session counters from the PhoneBlock web UI.
- Adds a Last call sensor for automations and a call notification blueprint
  with Spam and Whitelist buttons for the Companion app.
- Adds status entities for SIP registration, the PhoneBlock account, the
  blocklist update (Current, Outdated after 26 hours without a successful
  update, or Error), the blocklist sizes and the last blocklist check.
- Adds Repairs warnings for persistent SIP registration and account problems.
- Adds Reconfigure for a new host or to find the app again, and diagnostics
  with redacted data.
- Formats numbers internationally where possible.
