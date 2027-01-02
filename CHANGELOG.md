# Changelog

## Unreleased

- Stop using a device property that Home Assistant removes in 2027.10.
  Without this change, cards with a `device` and actions that target a device
  would stop working there. Home Assistant 2026.12 logs a warning about it
  (#34).

## 0.4.1 (2026-12-29)

- Fix adding a dongle, Docker or Linux device by its address, and changing
  the address later: The form failed with "Unknown error occurred" (#29).
- An address that is not a host name or IP address with an optional port now
  shows an error in the form. Spaces before and after it are ignored.
- Diagnostics no longer contain the error text of the last blocklist update.

## 0.4.0 (2026-12-20)

- Add a caller without a name to a Fritz!Box phonebook, with `+ Contact` on
  the card or with the new `phoneblock.add_contact` action. Needs the
  Fritz!Box setup from the SIP wizard, and for the app version 2.0.2.4 or
  newer.
- The card's dialog warns when the number is rated as spam: With a PhoneBlock
  token, adding it also moves it onto the PhoneBlock whitelist.

## 0.3.1 (2026-12-15)

- The Marketplace (HACS) lists the integration as "PhoneBlock Integration",
  so its update no longer looks like the one of the PhoneBlock app.
- A calls card without `device` now chooses again when a PhoneBlock is added
  or removed: It asks for a device when a second PhoneBlock finishes loading,
  instead of staying on the first one (#11).
- From this release on, the release workflow attaches `phoneblock.zip`,
  and HACS installs from it. Older releases still install from the source.

## 0.3.0 (2026-12-09)

### Breaking changes

- The "Spam blocked" sensors are now "Blocked" (German "Blockiert"), since
  they also count rejected calls without caller ID. Their entity IDs change
  with the name:
  - `sensor.phoneblock_spam_blocked_all_time` is now
    `sensor.phoneblock_blocked_all_time`.
  - `sensor.phoneblock_spam_blocked_session` is now
    `sensor.phoneblock_blocked_session`.

  Home Assistant moves history and long-term statistics to the new IDs,
  unless it still has old data under a new ID from an earlier entity.
  Dashboards, automations, scripts and templates that use the old IDs do not
  update themselves: Replace the old IDs there by hand. Entity IDs you renamed
  yourself stay as they are. If a PhoneBlock device has its own name, the
  IDs contain it as well, for example
  `sensor.phoneblock_kitchen_blocked_all_time`.

### Changes

- The recent calls card shows the grey text `no caller ID` instead of the
  raw word (such as `anonymous`) or the dash for every call without a usable
  number. Such rows have no link and no button. With dongle firmware that
  rejects calls without caller ID (PhoneBlock pull request
  haumacher/phoneblock#854), these calls show `Rejected` with a grey cross.
- Counts the new `anonymous` assessment as blocked in the all-time counters
  and lists it under its own key in the call summary. This needs dongle
  firmware with the suppressed-number announcement (PhoneBlock pull request
  haumacher/phoneblock#854).
- Notification blueprint: Calls without caller ID show `No caller ID`
  instead of the number or the raw word. A rejected call gets the title
  `PhoneBlock: Call rejected` and the text `Rejected (no caller ID)`. An
  imported blueprint does not update itself: Use `Re-import blueprint` in
  its menu under Settings > Automations & scenes > Blueprints to get the new
  texts. Automations made from it keep working either way.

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
