// Assessments the dongle blocked, and the ones a user may still rate as spam.
const BLOCKED = ["spam", "spam_list", "blacklist", "name_pattern"];
// Number values that mean the caller withheld the caller ID.
const SUPPRESSED = /^(anonymous|withheld|restricted|private|unavailable|unknown)$/i;
const OPEN = ["unknown", "suspect", "error"];

class PhoneBlockCallsCard extends HTMLElement {
  constructor() {
    super();
    // A shadow root keeps the card's styles away from the rest of the page.
    this._root = this.attachShadow({ mode: "open" });
    this._pending = new Set();
    this._buttons = new Map();
    this._sampleTimes = new WeakMap();
  }

  disconnectedCallback() {
    this._rowObserver?.disconnect();
    this._timeObserver?.disconnect();
    document.fonts?.removeEventListener("loadingdone", this._alignTimes);
    this.unsubscribe();
  }

  connectedCallback() {
    if (this._hass && this.config) this.subscribe();
    if (this._rendered) this.render();
  }

  // The integration sends the call list over the Home Assistant connection:
  // once on subscribe and again whenever it changes. No entity is involved.
  subscribe() {
    const connection = this._hass?.connection;
    const device = this.config?.device;
    if (!connection || (this._unsubscribe && this._subscribedTo === connection &&
        this._subscribedDevice === device)) return;
    this.unsubscribe();
    this._subscribedTo = connection;
    this._subscribedDevice = device;
    this._data = null;
    this._error = null;
    const token = {};
    this._subscription = token;
    const request = connection.subscribeMessage((data) => {
      if (this._subscription !== token) return;
      if (data.error === "device_required") {
        // The PhoneBlock picked without a device no longer resolves (one was
        // added or removed). Subscribe once more: It picks the only remaining
        // PhoneBlock or fails with device_required, which does not retry.
        this.unsubscribe();
        this.subscribe();
        if (this._hass) this.render();
        return;
      }
      this._data = data;
      this._error = null;
      if (this._hass) this.render();
    }, { type: "phoneblock/calls/subscribe", ...(device ? { device_id: device } : {}) });
    this._unsubscribe = () => request.then((unsubscribe) => unsubscribe(), () => {});
    request.catch((error) => {
      if (this._subscription !== token) return;
      this._error = error?.code === "device_required" ? "device_required" : "unavailable";
      if (this._hass) this.render();
    });
  }

  unsubscribe() {
    this._subscription = null;
    this._unsubscribe?.();
    this._unsubscribe = null;
  }

  setConfig(config) {
    // The visual editor may leave cleared fields as null or "".
    config = Object.fromEntries(Object.entries(config || {})
      .filter(([, value]) => value !== null && value !== ""));
    if (config.device !== undefined && typeof config.device !== "string") {
      throw new Error("device must be a device id");
    }
    if (config.max_rows !== undefined &&
        (!Number.isInteger(config.max_rows) || config.max_rows < 1)) {
      throw new Error("max_rows must be a positive integer");
    }
    if (config.visible_rows !== undefined &&
        (!Number.isInteger(config.visible_rows) || config.visible_rows < 1)) {
      throw new Error("visible_rows must be a positive integer");
    }
    if (config.hide_title !== undefined && typeof config.hide_title !== "boolean") {
      throw new Error("hide_title must be a boolean");
    }
    if (config.test_mode !== undefined && typeof config.test_mode !== "boolean") {
      throw new Error("test_mode must be a boolean");
    }
    this.config = { max_rows: 10, ...config };
    if (this._hass) {
      if (this.isConnected !== false) this.subscribe();
      this.render();
    }
  }

  static getStubConfig() {
    return { max_rows: 10 };
  }

  // Visual editor: Home Assistant builds the form from this schema.
  static getConfigForm() {
    const de = (document.documentElement.lang || navigator.language || "")
      .toLowerCase().startsWith("de");
    const labels = de ? {
      device: "PhoneBlock-Ger\u00e4t", title: "Titel",
      hide_title: "Titel ausblenden", max_rows: "Maximale Anzahl Zeilen",
      visible_rows: "Sichtbare Zeilen (dar\u00fcber scrollen)",
      test_mode: "Testmodus (Kn\u00f6pfe senden nichts)",
    } : {
      device: "PhoneBlock device", title: "Title",
      hide_title: "Hide title", max_rows: "Maximum rows",
      visible_rows: "Visible rows (scroll beyond)",
      test_mode: "Test mode (buttons send nothing)",
    };
    const helpers = de ? {
      device: "Leer lassen, wenn nur ein PhoneBlock eingerichtet ist",
      title: "Leer lassen f\u00fcr \u201ePhoneBlock: Letzte Anrufe\u201c",
      visible_rows: "Leer lassen, um alle Zeilen ohne Scrollen zu zeigen",
    } : {
      device: "Leave empty when only one PhoneBlock is set up",
      title: "Leave empty for \u201cPhoneBlock: Recent Calls\u201d",
      visible_rows: "Leave empty to show all rows without scrolling",
    };
    return {
      schema: [
        { name: "device", selector: { device: { integration: "phoneblock" } } },
        { name: "title", selector: { text: {} } },
        { name: "hide_title", selector: { boolean: {} } },
        { type: "grid", name: "", schema: [
          { name: "max_rows", selector: { number: { min: 1, max: 100, mode: "box" } } },
          { name: "visible_rows", selector: { number: { min: 1, max: 100, mode: "box" } } },
        ] },
        { name: "test_mode", selector: { boolean: {} } },
      ],
      computeLabel: (item) => labels[item.name],
      computeHelper: (item) => helpers[item.name],
    };
  }

  getCardSize() {
    return 3;
  }

  set hass(hass) {
    const previousLanguage = this._hass && this._hass.language;
    const previousLocale = this._hass?.locale;
    const previousTimeZone = this._hass?.config?.time_zone;
    this._hass = hass;
    if (this.config && (!this._rendered || previousLanguage !== hass.language ||
        ["language", "time_format", "date_format", "time_zone"].some(
          (key) => previousLocale?.[key] !== hass.locale?.[key]
        ) || previousTimeZone !== hass.config?.time_zone)) {
      this.render();
    }
    if (this.config && this.isConnected !== false) this.subscribe();
  }

  render() {
    if (this._dialog) {
      this._renderAfterDialog = true;
      return;
    }
    this._rendered = true;
    this._rowObserver?.disconnect();
    this._rowObserver = null;
    this._timeObserver?.disconnect();
    document.fonts?.removeEventListener("loadingdone", this._alignTimes);
    this._alignTimes = null;
    const de = this._hass.language.startsWith("de");
    const text = de ? {
      title: "PhoneBlock: Letzte Anrufe", empty: "Noch keine Anrufe", unavailable: "Nicht verf\u00fcgbar",
      success: "Bewertung gesendet", report: "Nummer als Spam melden",
      whitelist: "Nummer auf die Whitelist setzen", cancel: "Abbrechen",
      testOk: "Testmodus: OK gedr\u00fcckt, nichts gesendet",
      testCancel: "Abgebrochen", unknownTime: "unbekannt",
      today: "heute", yesterday: "gestern",
      blacklist: "Blacklist", spamList: "Blockliste", number: "Nummer", range: "Bereich",
      direct: "direkt", votesRange: "Range", suspect: "SPAM-VERDACHT",
      namePattern: "SPAM (Namensmuster)", legitimate: "Legitim", error: "Fehler",
      unknown: "Unbekannt", anonymous: "Abgewiesen", noCallerId: "unterdr\u00fcckte Rufnummer",
      loading: "Wird geladen \u2026",
      deviceRequired: "Bitte ein PhoneBlock-Ger\u00e4t in der Karte ausw\u00e4hlen",
    } : {
      title: "PhoneBlock: Recent Calls", empty: "No calls yet", unavailable: "Unavailable",
      success: "Rating sent", report: "Report this number as spam",
      whitelist: "Add the number to the whitelist", cancel: "Cancel",
      testOk: "Test mode: OK pressed, nothing sent", testCancel: "Cancelled",
      unknownTime: "unknown", today: "today", yesterday: "yesterday",
      blacklist: "blacklist", spamList: "blocklist", number: "number", range: "range",
      direct: "direct", votesRange: "range", suspect: "SPAM-SUSPECT",
      namePattern: "SPAM (Name Pattern)", legitimate: "Legitimate", error: "Error",
      unknown: "Unknown", anonymous: "Rejected", noCallerId: "no caller ID",
      loading: "Loading \u2026",
      deviceRequired: "Choose a PhoneBlock device in the card settings",
    };
    this._root.replaceChildren();
    const timeSpans = [];
    this._buttons.clear();
    const card = document.createElement("ha-card");
    const style = document.createElement("style");
    style.textContent = `
      :host { display: block; }
      .title { padding: 16px; font-size: 1.3em; font-weight: 500; }
      .row { padding: 12px 16px; border-top: 1px solid var(--divider-color);
        display: flex; align-items: center; gap: 8px; }
      .rows-scroll { overflow-y: auto; }
      .caller { flex: 1 1 auto; min-width: 0; }
      .name { font-weight: 600; overflow: hidden; text-overflow: ellipsis;
        white-space: nowrap; }
      .caller { position: relative; padding-left: 1.6em; }
      .name::before { position: absolute; left: 0; width: 1.2em; text-align: center; }
      .name.contact::before { content: "\\2713"; color: var(--success-color); }
      .name.spam { color: var(--error-color); }
      .name.spam::before { content: "\\2717"; }
      .name.unknown::before { content: "?"; color: var(--warning-color); }
      .name.rejected::before { content: "\\2717"; }
      .name.legitimate { color: var(--success-color); }
      .name.secondary, .details { color: var(--secondary-text-color); }
      .details { font-size: .85em; overflow: hidden; text-overflow: ellipsis;
        white-space: nowrap; }
      .details { font-variant-numeric: tabular-nums; }
      .details .time { display: inline-block; }
      .details .number { margin-left: .6em; }
      .details a.number { color: var(--primary-color); text-decoration: underline; }
      .details a.number:focus-visible { outline: 2px solid var(--primary-color);
        outline-offset: 2px; }
      button { flex: none; min-height: 44px; padding: 8px 14px; cursor: pointer;
        color: var(--primary-color); background: var(--card-background-color);
        border: 1px solid var(--divider-color); border-radius: 8px; font: inherit; }
      .message { padding: 16px; color: var(--secondary-text-color); }
      dialog { color: var(--primary-text-color); background: var(--card-background-color);
        border: 0; border-radius: 12px; max-width: min(90vw, 480px); }
      dialog::backdrop { background: rgba(0, 0, 0, .5); }
      .dialog-body { padding: 16px; color: var(--primary-text-color); }
      .dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
      .contact-field { display: block; margin-top: 12px; }
      .contact-field[hidden] { display: none; }
      .contact-title { font-size: 1.2em; font-weight: 500; margin-bottom: 8px; }
      .contact-number { font-weight: 600; }
      .contact-field input:not([type=checkbox]), .contact-field select {
        display: block; box-sizing: border-box; width: 100%; padding: 8px; font: inherit; }
      .contact-warning, .contact-error { color: var(--warning-color, var(--error-color));
        margin-top: 12px; }
    `;
    card.append(style);
    if (this.config.hide_title !== true) {
      const heading = document.createElement("div");
      heading.className = "title";
      heading.textContent = this.config.title || text.title;
      card.append(heading);
    }
    const data = this._data;
    const calls = data && data.available ? data.calls : null;
    if (!Array.isArray(calls)) {
      const message = document.createElement("div");
      message.className = "message";
      message.textContent = this._error === "device_required" ? text.deviceRequired
        : !data && !this._error ? text.loading : text.unavailable;
      card.append(message);
    } else if (!calls.length) {
      const message = document.createElement("div");
      message.className = "message";
      message.textContent = text.empty;
      card.append(message);
    } else {
      const rowsContainer = this.config.visible_rows === undefined
        ? card : document.createElement("div");
      if (rowsContainer !== card) {
        rowsContainer.className = "rows-scroll";
        card.append(rowsContainer);
      }
      if (!this._sampleTimes.has(data)) {
        const fetched = data.fetched_at;
        this._sampleTimes.set(data, Number.isFinite(fetched) && fetched >= 0
          ? fetched * 1000 : Date.now());
      }
      for (const call of calls.slice(0, this.config.max_rows)) {
        const row = document.createElement("div");
        row.className = "row";
        const caller = document.createElement("div");
        caller.className = "caller";
        const display = call.display || "";
        const numberDisplay = /\d/.test(display) && /^[+0-9 /().\t-]+$/.test(display);
        const suppressed = !call.number || SUPPRESSED.test(call.number);
        const displayNumber = suppressed ? text.noCallerId
          : call.display_number || call.number;
        const name = document.createElement("div");
        const spamMarker = /^[ \t]*spam(?:$|[:\s\-_.])/i.test(display);
        // A withheld caller may still send a name such as "Anonymous"; it is
        // never a contact, so the verdict stays in the name slot. A contact
        // with a real number keeps its name, even one like "Private".
        const contactName = numberDisplay || spamMarker || call.assessment === "name_pattern" ||
          call.assessment === "anonymous" || (suppressed && SUPPRESSED.test(display.trim()))
          ? "" : display;
        const spamVerdict = BLOCKED.includes(call.assessment) ||
          call.assessment === "suspect";
        const verdictColor = spamMarker || spamVerdict ? "spam"
          : call.assessment === "legitimate" ? "legitimate" : "secondary";
        const verdictText = spamMarker && !spamVerdict
          ? "SPAM" : this.verdict(call, text);
        const unknown = verdictText === text.unknown ? " unknown" : "";
        const rejected = call.assessment === "anonymous" ? " rejected" : "";
        name.className = contactName ? "name contact" : `name ${verdictColor}${unknown}${rejected}`;
        name.textContent = contactName || verdictText;
        const details = document.createElement("div");
        details.className = "details";
        const when = document.createElement("span");
        when.className = "time";
        timeSpans.push(when);
        when.textContent = this.formatTime(call, text, this._sampleTimes.get(data));
        const linkNumber = !suppressed && /^\+?[0-9]+$/.test(call.number || "") &&
          (call.assessment === "name_pattern" || !display.trim() || numberDisplay || spamMarker);
        const number = document.createElement(linkNumber ? "a" : "span");
        number.className = "number";
        number.textContent = displayNumber;
        if (linkNumber) {
          number.setAttribute("href",
            `https://phoneblock.net/phoneblock/nums/${encodeURIComponent(call.number)}`);
          number.setAttribute("target", "_blank");
          number.setAttribute("rel", "noopener noreferrer");
          number.addEventListener("click", (event) => event.stopPropagation());
        }
        details.append(when, number);
        caller.append(name, details);
        row.append(caller);
        const report = OPEN.includes(call.assessment) && !contactName;
        const whitelist = BLOCKED.includes(call.assessment);
        if (/^\+?[0-9]{3,31}$/.test(call.number || "") &&
            data.token_set && (report || whitelist)) {
          const button = document.createElement("button");
          button.textContent = report ? "\u26a0 Spam" : "\u2713 Whitelist";
          button._phoneblockAction = report ? "spam" : "whitelist";
          button.disabled = this._pending.has(call.number);
          if (!this._buttons.has(call.number)) this._buttons.set(call.number, []);
          this._buttons.get(call.number).push(button);
          button.addEventListener("click", async () => {
            if (this._pending.has(call.number) || this._dialog) return;
            const prompt = report ? text.report : text.whitelist;
            const testMode = this.config.test_mode === true;
            const confirmed = await this.confirm(
              `${prompt}: ${displayNumber}?`, text, button, call.number
            );
            if (!confirmed) {
              if (testMode) this.notify(text.testCancel);
              return;
            }
            if (testMode) {
              this.notify(text.testOk);
              return;
            }
            this._pending.add(call.number);
            for (const item of this._buttons.get(call.number) || []) item.disabled = true;
            try {
              await this._hass.callService("phoneblock",
                report ? "report_spam" : "add_to_whitelist", {
                  number: call.number,
                  device_id: data.device_id,
                });
              this.notify(text.success);
            } catch (error) {
              this.notify(error.message || String(error));
            } finally {
              this._pending.delete(call.number);
              for (const item of this._buttons.get(call.number) || []) item.disabled = false;
            }
          });
          row.append(button);
        }
        // Only rows without any name: A name, even one like "Spam ...", comes
        // from a phonebook already.
        if (data.phonebook_available && /^\+?[0-9]{3,31}$/.test(call.number || "") &&
            !display.trim() &&
            (OPEN.includes(call.assessment) ||
             ["spam", "spam_list", "blacklist"].includes(call.assessment))) {
          const button = document.createElement("button");
          button.textContent = de ? "+ Kontakt" : "+ Contact";
          button._phoneblockAction = "contact";
          button.disabled = this._pending.has(call.number);
          if (!this._buttons.has(call.number)) this._buttons.set(call.number, []);
          this._buttons.get(call.number).push(button);
          button.addEventListener("click", () => {
            if (!this._pending.has(call.number) && !this._dialog) {
              this.contactDialog(call, data, text, button, de, displayNumber);
            }
          });
          row.append(button);
        }
        rowsContainer.append(row);
      }
    }
    this._root.append(card);
    // One width for every time, so the numbers start in one column. The
    // card is not laid out yet while it renders, so measure again on the
    // next frame, on card width changes, and when fonts finish loading.
    const alignTimes = () => {
      for (const span of timeSpans) span.style.minWidth = "";
      const widths = timeSpans.map((span) => span.getBoundingClientRect?.().width || 0);
      const widest = Math.max(0, ...widths);
      if (widest > 0) {
        for (const span of timeSpans) span.style.minWidth = `${Math.ceil(widest)}px`;
      }
      return widest > 0;
    };
    if (!alignTimes() && typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => alignTimes());
    }
    if (timeSpans.length && typeof ResizeObserver !== "undefined") {
      let cardWidth;
      this._timeObserver = new ResizeObserver((entries) => {
        const width = entries[0].contentRect.width;
        if (width !== cardWidth) {
          cardWidth = width;
          alignTimes();
        }
      });
      this._timeObserver.observe(card);
    }
    if (timeSpans.length && document.fonts) {
      this._alignTimes = alignTimes;
      document.fonts.addEventListener("loadingdone", this._alignTimes);
    }
    if (this.config.visible_rows !== undefined && Array.isArray(calls) && calls.length) {
      const container = card.children[card.children.length - 1];
      const visible = Array.from(container.children).slice(0, this.config.visible_rows);
      const measure = () => {
        const heights = visible.map((row) => row.getBoundingClientRect?.().height || 0);
        container.style.height = `${heights.every((height) => height > 0)
          ? heights.reduce((sum, height) => sum + height, 0) : visible.length * 80}px`;
      };
      measure();
      if (typeof ResizeObserver !== "undefined") {
        this._rowObserver = new ResizeObserver(measure);
        visible.forEach((row) => this._rowObserver.observe(row));
      }
    }
  }

  verdict(call, text) {
    const scope = call.wildcard ? text.range : text.number;
    const votes = `${call.direct_votes ?? 0} ${text.direct}, ` +
      `${call.range_votes ?? 0} ${text.votesRange}`;
    switch (call.assessment) {
      case "blacklist": return `SPAM (${text.blacklist}, ${scope})`;
      case "spam_list": return `SPAM (${text.spamList}, ${scope})`;
      case "spam": return call.direct_votes || call.range_votes ? `SPAM (${votes})` : "SPAM";
      case "suspect": return `${text.suspect} (${votes})`;
      case "name_pattern": return text.namePattern;
      case "legitimate": return text.legitimate;
      case "anonymous": return text.anonymous;
      case "test": return "Test";
      case "error": return text.error;
      default: return text.unknown;
    }
  }

  formatTime(call, text, sampleTime) {
    const now = Date.now();
    const instant = Number.isFinite(call.age_s) && call.age_s >= 0
      ? sampleTime - call.age_s * 1000
      : Number.isFinite(call.epoch_s) && call.epoch_s > 0
        ? Math.min(now, call.epoch_s * 1000) : null;
    if (instant === null) return text.unknownTime;
    const date = new Date(instant);
    if (!Number.isFinite(date.getTime())) return text.unknownTime;
    const settings = this._hass.locale || {};
    const locale = settings.language || this._hass.language || undefined;
    const timeZone = settings.time_zone === "server"
      ? this._hass.config?.time_zone : undefined;
    const timeFormat = settings.time_format || "language";
    const amPm = timeFormat === "12" || (
      (timeFormat === "language" || timeFormat === "system") &&
      ["h11", "h12"].includes(new Intl.DateTimeFormat(
        timeFormat === "system" ? undefined : locale, { hour: "numeric" }
      ).resolvedOptions().hourCycle)
    );
    const time = new Intl.DateTimeFormat(locale, {
      hour: "2-digit", minute: "2-digit", hourCycle: amPm ? "h12" : "h23", timeZone,
    }).format(date);
    const dayFormatter = new Intl.DateTimeFormat("en-US", {
      year: "numeric", month: "numeric", day: "numeric", timeZone,
    });
    const dayNumber = (value) => {
      const parts = dayFormatter.formatToParts(value);
      const get = (type) => Number(parts.find((part) => part.type === type).value);
      return Date.UTC(get("year"), get("month") - 1, get("day")) / 86400000;
    };
    const daysAgo = dayNumber(new Date(now)) - dayNumber(date);
    if (daysAgo === 0) return `${text.today} ${time}`;
    if (daysAgo === 1) return `${text.yesterday} ${time}`;
    const dateFormat = settings.date_format || "language";
    const yearFormatter = new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone });
    const showYear = yearFormatter.format(date) !== yearFormatter.format(new Date(now));
    const formatter = new Intl.DateTimeFormat(dateFormat === "system" ? undefined : locale, {
      ...(showYear ? { year: "numeric" } : {}), month: "2-digit", day: "2-digit", timeZone,
    });
    if (dateFormat === "language" || dateFormat === "system") {
      return `${formatter.format(date)} ${time}`;
    }
    const parts = formatter.formatToParts(date);
    const get = (type) => parts.find((part) => part.type === type)?.value;
    const separator = get("literal");
    const last = parts[parts.length - 1];
    const suffix = last.type === "literal" && !(locale === "bg" && dateFormat === "YMD")
      ? last.value : "";
    const order = { DMY: ["day", "month", "year"], MDY: ["month", "day", "year"],
      YMD: ["year", "month", "day"] };
    return `${order[dateFormat].filter((part) => showYear || part !== "year")
      .map(get).join(separator)}${suffix} ${time}`;
  }

  confirm(message, text, trigger, number) {
    return new Promise((resolve) => {
      const haDialog = Boolean(customElements.get("ha-dialog"));
      const dialog = document.createElement(haDialog ? "ha-dialog" : "dialog");
      const action = trigger._phoneblockAction;
      this._dialog = dialog;
      dialog.setAttribute("role", "dialog");
      dialog.setAttribute("aria-modal", "true");
      dialog.setAttribute("aria-label", message);
      const legacyDialog = haDialog && !("accessibleLabel" in dialog);
      if (legacyDialog) dialog.heading = message;
      else if (haDialog) {
        dialog.accessibleLabel = message;
        dialog.withoutHeader = true;
      }
      const body = document.createElement("div");
      body.className = "dialog-body";
      const description = document.createElement("div");
      description.textContent = message;
      const actions = document.createElement("div");
      actions.className = "dialog-actions";
      const cancel = document.createElement("button");
      cancel.textContent = text.cancel;
      cancel.setAttribute("autofocus", "");
      const ok = document.createElement("button");
      ok.textContent = "OK";
      actions.append(cancel, ok);
      if (!legacyDialog) body.append(description);
      body.append(actions);
      dialog.append(body);
      const finish = (result) => {
        if (this._dialog !== dialog) return;
        this._dialog = null;
        dialog.remove();
        if (this._renderAfterDialog) {
          this._renderAfterDialog = false;
          this.render();
        }
        const buttons = this._buttons.get(number) || [];
        const button = buttons.includes(trigger) ? trigger
          : buttons.find((item) => item._phoneblockAction === action);
        if (button?.isConnected) button.focus();
        else {
          this.setAttribute("tabindex", "-1");
          this.focus();
        }
        resolve(result);
      };
      cancel.addEventListener("click", () => finish(false));
      ok.addEventListener("click", () => finish(true));
      dialog.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          finish(false);
        } else if (event.key === "Enter") {
          event.preventDefault();
          event.stopPropagation();
          const target = event.composedPath?.()[0] || event.target;
          if (target === cancel) finish(false);
          else if (target === ok) finish(true);
        }
      }, true);
      dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        finish(false);
      });
      dialog.addEventListener("closed", () => finish(false));
      dialog.addEventListener("close", () => finish(false));
      this._root.append(dialog);
      if (haDialog) {
        dialog.open = true;
        dialog.addEventListener("opened", () => {
          if (this._dialog === dialog) cancel.focus();
        });
      } else {
        dialog.showModal();
        cancel.focus();
      }
    });
  }

  contactDialog(call, data, text, trigger, de, displayNumber) {
    const t = de ? {
      title: "Kontakt in der Fritz!Box anlegen",
      hint: "Der Kontakt bleibt in der Fritz!Box und wird nicht an PhoneBlock gesendet.",
      name: "Name", type: "Nummerntyp", vip: "Wichtige Person (VIP)",
      types: ["Privat", "Mobil", "Arbeit", "Fax privat", "Fax Arbeit"],
      save: "Anlegen", book: "Telefonbuch", readonly: "schreibgesch\u00fctzt",
      none: "Kein beschreibbares Telefonbuch verf\u00fcgbar.",
      warning: "Diese Nummer ist als Spam bewertet. Als Kontakt angelegt, kommt sie auch auf deine " +
        "PhoneBlock-Whitelist, und PhoneBlock blockiert sie nicht mehr.",
      success: "Kontakt angelegt",
      errors: {
        invalid: "Die Angaben sind ung\u00fcltig.", invalid_name: "Gib einen Namen ein.",
        invalid_number: "Die Nummer ist ung\u00fcltig.",
        invalid_type: "Der Nummerntyp ist ung\u00fcltig.",
        no_fritzbox: "Richte die Fritz!Box im SIP-Assistenten ein.",
        no_phonebook: "W\u00e4hle ein Telefonbuch.",
        not_writable: "Das Telefonbuch ist schreibgesch\u00fctzt.",
        phonebook_moved: "Das Telefonbuch wurde verschoben. W\u00e4hle es erneut.",
        tr064: "Die Fritz!Box konnte das Telefonbuch nicht aktualisieren.",
        oom: "PhoneBlock hat nicht genug Speicher.",
        fallback: "Der Kontakt konnte nicht angelegt werden.",
      },
    } : {
      title: "Add contact to the Fritz!Box",
      hint: "The contact stays in the Fritz!Box and is not sent to PhoneBlock.",
      name: "Name", type: "Number type", vip: "Important person (VIP)",
      types: ["Home", "Mobile", "Work", "Home fax", "Work fax"],
      save: "Save", book: "Phonebook", readonly: "read-only",
      none: "No writable phonebook available.",
      warning: "This number is rated as spam. Adding it as a contact also moves it onto your " +
        "PhoneBlock whitelist, so PhoneBlock no longer blocks it.",
      success: "Contact added",
      errors: {
        invalid: "The details are invalid.", invalid_name: "Enter a name.",
        invalid_number: "The number is invalid.", invalid_type: "The number type is invalid.",
        no_fritzbox: "Set up the Fritz!Box in the SIP wizard.", no_phonebook: "Choose a phonebook.",
        not_writable: "The phonebook is read-only.",
        phonebook_moved: "The phonebook moved. Choose it again.",
        tr064: "The Fritz!Box could not update the phonebook.", oom: "PhoneBlock ran out of memory.",
        fallback: "The contact could not be added.",
      },
    };
    const haDialog = Boolean(customElements.get("ha-dialog"));
    const dialog = document.createElement(haDialog ? "ha-dialog" : "dialog");
    const legacy = haDialog && !("accessibleLabel" in dialog);
    this._dialog = dialog;
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-label", t.title);
    if (legacy) dialog.heading = t.title;
    else if (haDialog) {
      dialog.accessibleLabel = t.title;
      dialog.withoutHeader = true;
    }
    const body = document.createElement("div");
    body.className = "dialog-body";
    const title = document.createElement("div");
    title.className = "contact-title";
    title.textContent = t.title;
    const number = document.createElement("div");
    number.className = "contact-number";
    // The same form as in the row, which the user just clicked.
    number.textContent = displayNumber;
    const hint = document.createElement("p");
    hint.textContent = t.hint;
    const field = (labelText, control) => {
      const label = document.createElement("label");
      label.className = "contact-field";
      const caption = document.createElement("span");
      caption.textContent = labelText;
      label.append(caption, control);
      return label;
    };
    const name = document.createElement("input");
    name.type = "text";
    name.maxLength = 47;
    name.required = true;
    const type = document.createElement("select");
    const types = ["home", "mobile", "work", "fax_home", "fax_work"];
    types.forEach((value, index) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = t.types[index];
      type.append(option);
    });
    type.value = "home";
    const vip = document.createElement("input");
    vip.type = "checkbox";
    const books = document.createElement("select");
    const bookField = field(t.book, books);
    bookField.hidden = true;
    const message = document.createElement("div");
    message.className = "contact-error";
    message.setAttribute("role", "status");
    const actions = document.createElement("div");
    actions.className = "dialog-actions";
    const cancel = document.createElement("button");
    cancel.textContent = text.cancel;
    cancel.setAttribute("autofocus", "");
    const save = document.createElement("button");
    save.textContent = t.save;
    actions.append(cancel, save);
    if (!legacy) body.append(title);
    body.append(number, hint, field(t.name, name), field(t.type, type), field(t.vip, vip),
      bookField, message);
    if (data.token_set && ["spam", "spam_list", "blacklist"].includes(call.assessment)) {
      const warning = document.createElement("p");
      warning.className = "contact-warning";
      warning.textContent = t.warning;
      body.append(warning);
    }
    body.append(actions);
    dialog.append(body);
    let pending = false;
    let closeWhenDone = false;
    let phonebooks = [];
    const finish = (success) => {
      if (this._dialog !== dialog) return;
      if (pending) {
        // Home Assistant may close its dialog while a save is running; finish
        // once the save is done, so the card does not keep waiting for it.
        closeWhenDone = true;
        return;
      }
      this._dialog = null;
      dialog.remove();
      if (this._renderAfterDialog) {
        this._renderAfterDialog = false;
        this.render();
      }
      const buttons = this._buttons.get(call.number) || [];
      const button = buttons.includes(trigger) ? trigger
        : buttons.find((item) => item._phoneblockAction === "contact");
      if (button?.isConnected) button.focus();
      else { this.setAttribute("tabindex", "-1"); this.focus(); }
      if (success) this.notify(success);
      else if (this.config.test_mode) this.notify(text.testCancel);
    };
    const submit = async () => {
      if (pending) return;
      if (!name.value?.trim()) { message.textContent = t.errors.invalid_name; return; }
      const selected = bookField.hidden ? null
        : phonebooks.find((book) => String(book.id) === books.value && book.writable === true);
      if (!bookField.hidden && !selected) { message.textContent = t.none; return; }
      if (this.config.test_mode) { finish(text.testOk); return; }
      pending = true;
      save.disabled = true;
      cancel.disabled = true;
      this._pending.add(call.number);
      for (const button of this._buttons.get(call.number) || []) button.disabled = true;
      try {
        await this._hass.connection.sendMessagePromise({
          type: "phoneblock/contact/add", device_id: data.device_id,
          number: call.number, name: name.value.trim(),
          number_type: type.value, vip: vip.checked === true,
          ...(selected ? { phonebook_id: String(selected.id), phonebook_name: selected.name } : {}),
        });
        pending = false;
        finish(t.success);
      } catch (error) {
        const code = error?.code;
        message.textContent = t.errors[code] || t.errors.fallback;
        if (["no_phonebook", "not_writable", "phonebook_moved"].includes(code)) {
          try {
            const result = await this._hass.connection.sendMessagePromise({
              type: "phoneblock/phonebooks", device_id: data.device_id,
            });
            phonebooks = result.phonebooks;
            if (!Array.isArray(phonebooks)) throw new Error("Invalid phonebooks");
            books.replaceChildren();
            for (const book of phonebooks) {
              const option = document.createElement("option");
              option.value = String(book.id);
              option.textContent = book.name + (book.writable ? "" : ` (${t.readonly})`);
              option.disabled = book.writable !== true;
              books.append(option);
            }
            bookField.hidden = false;
            const preferred = phonebooks.find((book) => book.writable === true &&
              String(book.id) === String(result.selected)) ||
              phonebooks.find((book) => book.writable === true);
            books.value = preferred ? String(preferred.id) : "";
            if (!preferred) message.textContent = t.none;
          } catch (lookupError) {
            message.textContent = t.errors[lookupError?.code] || t.errors.fallback;
          }
        }
      } finally {
        pending = false;
        save.disabled = false;
        cancel.disabled = false;
        this._pending.delete(call.number);
        for (const button of this._buttons.get(call.number) || []) button.disabled = false;
        if (closeWhenDone && this._dialog === dialog) {
          finish(false);
          if (message.textContent) this.notify(message.textContent);
        }
      }
    };
    cancel.addEventListener("click", () => finish(false));
    save.addEventListener("click", submit);
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault(); event.stopPropagation(); finish(false);
      } else if (event.key === "Enter") {
        const target = event.composedPath?.()[0] || event.target;
        if (target === cancel) {
          event.preventDefault(); event.stopPropagation(); finish(false);
        } else if (target === name || target === save) {
          event.preventDefault(); event.stopPropagation(); submit();
        }
      }
    }, true);
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish(false); });
    dialog.addEventListener("closed", () => finish(false));
    dialog.addEventListener("close", () => finish(false));
    this._root.append(dialog);
    if (haDialog) {
      dialog.open = true;
      dialog.addEventListener("opened", () => { if (this._dialog === dialog) cancel.focus(); });
    } else { dialog.showModal(); cancel.focus(); }
  }

  notify(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message }, bubbles: true, composed: true,
    }));
  }
}

customElements.define("phoneblock-calls-card", PhoneBlockCallsCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "phoneblock-calls-card",
  name: "PhoneBlock Recent Calls",
  description: "Recent calls from PhoneBlock with Spam and Whitelist actions",
  preview: true,
  documentationURL: "https://github.com/YaannnTech/HA-PhoneBlock-Integration#the-card",
});
