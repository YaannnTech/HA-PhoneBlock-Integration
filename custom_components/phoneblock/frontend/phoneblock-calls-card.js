class PhoneBlockCallsCard extends HTMLElement {
  constructor() {
    super();
    this._pending = new Set();
    this._buttons = new Map();
  }

  setConfig(config) {
    if (!config.entity) throw new Error("An entity is required");
    if (config.max_rows !== undefined &&
        (!Number.isInteger(config.max_rows) || config.max_rows < 1)) {
      throw new Error("max_rows must be a positive integer");
    }
    this.config = { max_rows: 10, ...config };
    if (this._hass) this.render();
  }

  static getStubConfig() {
    return { entity: "sensor.phoneblock_calls", max_rows: 10 };
  }

  getCardSize() {
    return 3;
  }

  set hass(hass) {
    const previous = this._hass && this.config &&
      this._hass.states[this.config.entity];
    const previousLanguage = this._hass && this._hass.language;
    this._hass = hass;
    if (this.config && (!this._rendered || previousLanguage !== hass.language ||
        previous !== hass.states[this.config.entity])) {
      this.render();
    }
  }

  render() {
    this._rendered = true;
    const de = this._hass.language.startsWith("de");
    const text = de ? {
      title: "Anrufe", empty: "Keine Anrufe", unavailable: "Nicht verf\u00fcgbar",
      spam: "Spam", notSpam: "Kein Spam", success: "Bewertung gesendet",
      report: "Als Spam melden", whitelist: "Als kein Spam markieren",
      unknownTime: "Zeit unbekannt", ago: "vor",
      verdicts: {
        blacklist: "Blockliste", spam_list: "Spamliste", spam: "Spam",
        name_pattern: "Namensmuster", suspect: "Verdacht",
        legitimate: "Legitim", test: "Test", error: "Fehler", unknown: "Unbekannt",
      },
    } : {
      title: "Calls", empty: "No calls", unavailable: "Unavailable",
      spam: "Spam", notSpam: "Not spam", success: "Rating sent",
      report: "Report as spam", whitelist: "Mark as not spam",
      unknownTime: "Time unknown", ago: "ago",
      verdicts: {
        blacklist: "Blocklist", spam_list: "Spam list", spam: "Spam",
        name_pattern: "Name pattern", suspect: "Suspect",
        legitimate: "Legitimate", test: "Test", error: "Error", unknown: "Unknown",
      },
    };
    this.replaceChildren();
    this._buttons.clear();
    const card = document.createElement("ha-card");
    const style = document.createElement("style");
    style.textContent = `
      .title { padding: 16px; font-size: 1.3em; font-weight: 500; }
      .row { padding: 12px 16px; border-top: 1px solid var(--divider-color);
        display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
      .caller { flex: 1 1 150px; overflow-wrap: anywhere; }
      .time { color: var(--secondary-text-color); font-size: .85em; }
      .badge { background: var(--secondary-background-color); border-radius: 12px;
        padding: 4px 8px; font-size: .8em; }
      button { min-height: 44px; padding: 8px 14px; cursor: pointer;
        color: var(--primary-color); background: var(--card-background-color);
        border: 1px solid var(--divider-color); border-radius: 8px; font: inherit; }
      .message { padding: 16px; color: var(--secondary-text-color); }
    `;
    card.append(style);
    const heading = document.createElement("div");
    heading.className = "title";
    heading.textContent = this.config.title || text.title;
    card.append(heading);
    const state = this._hass.states[this.config.entity];
    const calls = state && state.attributes.calls;
    if (!state || !Array.isArray(calls) || state.state === "unavailable") {
      const message = document.createElement("div");
      message.className = "message";
      message.textContent = text.unavailable;
      card.append(message);
    } else if (!calls.length) {
      const message = document.createElement("div");
      message.className = "message";
      message.textContent = text.empty;
      card.append(message);
    } else {
      for (const call of calls.slice(0, this.config.max_rows)) {
        const row = document.createElement("div");
        row.className = "row";
        const caller = document.createElement("div");
        caller.className = "caller";
        const name = document.createElement("div");
        name.textContent = call.display || call.number || "-";
        const time = document.createElement("div");
        time.className = "time";
        if (call.epoch_s > 0 || (Number.isFinite(call.age_s) && call.age_s >= 0)) {
          const age = call.epoch_s > 0 ? Date.now() / 1000 - call.epoch_s : call.age_s;
          const seconds = Math.max(0, Math.floor(age));
          const minutes = Math.floor(seconds / 60);
          const value = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h`;
          time.textContent = de ? `${text.ago} ${value}` : `${value} ${text.ago}`;
        } else {
          time.textContent = text.unknownTime;
        }
        caller.append(name, time);
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = text.verdicts[call.assessment] || text.verdicts.unknown;
        row.append(caller, badge);
        const open = ["unknown", "suspect", "error"].includes(call.assessment);
        const spam = ["spam", "spam_list", "blacklist", "name_pattern"]
          .includes(call.assessment);
        const display = call.display || "";
        const numberDisplay = /\d/.test(display) && /^[+0-9 /().\t-]+$/.test(display);
        const spamMarker = /^[ \t]*spam(?:$|[: \t\-_.])/i.test(display);
        const contactName = display && !numberDisplay && !spamMarker;
        const report = open && !contactName;
        const whitelist = spam;
        if (/^\+?[0-9]{3,31}$/.test(call.number || "") &&
            state.attributes.token_set && (report || whitelist)) {
          const button = document.createElement("button");
          button.textContent = report ? text.spam : text.notSpam;
          button.disabled = this._pending.has(call.number);
          if (!this._buttons.has(call.number)) this._buttons.set(call.number, []);
          this._buttons.get(call.number).push(button);
          button.addEventListener("click", async () => {
            if (this._pending.has(call.number)) return;
            const prompt = report ? text.report : text.whitelist;
            if (!window.confirm(`${prompt}: ${call.number}?`)) return;
            this._pending.add(call.number);
            for (const item of this._buttons.get(call.number) || []) item.disabled = true;
            try {
              await this._hass.callService("phoneblock",
                report ? "report_spam" : "mark_not_spam", {
                  number: call.number,
                  config_entry_id: state.attributes.config_entry_id,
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
        card.append(row);
      }
    }
    this.append(card);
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
  name: "PhoneBlock Calls",
  description: "Recent PhoneBlock calls",
});
