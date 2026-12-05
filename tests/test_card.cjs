const assert = require("node:assert/strict");

class Element {
  constructor(tag = "") {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.style = {};
    this.isConnected = true;
  }
  append(...elements) {
    for (const element of elements) {
      element.parent = this;
      this.children.push(element);
    }
  }
  replaceChildren(...elements) { this.children = []; this.append(...elements); }
  remove() {
    if (this.parent) {
      this.parent.children = this.parent.children.filter((child) => child !== this);
      this.parent = null;
    }
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) {
    (this.listeners[name] ||= []).push(callback);
  }
  dispatchEvent(event) { this.event = event; }
  emit(name, event = {}) {
    for (const callback of this.listeners[name] || []) callback(event);
  }
  getRootNode() { return this.parent ? this.parent.getRootNode() : document; }
  focus() { this.getRootNode().activeElement = this; }
  showModal() { this.modal = true; }
}
global.HTMLElement = Element;
global.document = {
  createElement: (tag) => {
    const element = new Element(tag);
    if (tag === "ha-dialog" && modernDialog) element.accessibleLabel = undefined;
    return element;
  },
  activeElement: null,
};
global.window = {};
global.CustomEvent = class {
  constructor(type, options) { this.type = type; Object.assign(this, options); }
};
let Card;
let haDialogDefined = false;
let modernDialog = false;
global.customElements = {
  define: (_name, value) => { Card = value; },
  get: (name) => name === "ha-dialog" && haDialogDefined,
};
require("../custom_components/phoneblock/frontend/phoneblock-calls-card.js");

function find(element, predicate) {
  return [
    ...(predicate(element) ? [element] : []),
    ...element.children.flatMap((child) => find(child, predicate)),
  ];
}
function rows(card) { return find(card, (item) => item.className === "row"); }
function actionButtons(card) {
  return rows(card).flatMap((row) => row.children.filter((item) => item.tag === "button"));
}
function setup(calls, language = "en", config = {}, callService = async () => {}) {
  const card = new Card();
  card.setConfig({ entity: "sensor.calls", max_rows: 30, ...config });
  card.hass = {
    language,
    states: { "sensor.calls": { state: String(calls.length), attributes: {
      calls, token_set: true, config_entry_id: "entry",
    } } },
    callService,
  };
  return card;
}
function key(dialog, keyName, target = dialog.getRootNode().activeElement) {
  const event = {
    key: keyName, target,
    preventDefault() { this.prevented = true; },
    stopPropagation() { this.stopped = true; },
  };
  dialog.emit("keydown", event);
  return event;
}
function dialogButtons(card) {
  return find(card._dialog, (item) => item.tag === "button");
}

async function main() {
  const verdictCalls = [
    { assessment: "spam_list", wildcard: true },
    { assessment: "spam_list", wildcard: false },
    { assessment: "blacklist", wildcard: true },
    { assessment: "blacklist", wildcard: false },
    { assessment: "spam", direct_votes: 2, range_votes: 3 },
    { assessment: "spam", direct_votes: 0, range_votes: 0 },
    { assessment: "suspect", direct_votes: 1, range_votes: 0 },
    { assessment: "suspect" },
    { assessment: "name_pattern" },
    { assessment: "legitimate" },
    { assessment: "test" },
    { assessment: "error" },
    { assessment: "unknown" },
    { assessment: "other" },
  ];
  const expected = {
    de: [
      "SPAM (Blockliste, Bereich)", "SPAM (Blockliste, Nummer)",
      "SPAM (Blacklist, Bereich)", "SPAM (Blacklist, Nummer)",
      "SPAM (2 direkt, 3 Range)", "SPAM", "SPAM-VERDACHT (1 direkt, 0 Range)",
      "SPAM-VERDACHT (0 direkt, 0 Range)", "SPAM (Namensmuster)",
      "legitim", "Test", "Fehler", "unbekannt", "unbekannt",
    ],
    en: [
      "SPAM (blocklist, range)", "SPAM (blocklist, number)",
      "SPAM (blacklist, range)", "SPAM (blacklist, number)",
      "SPAM (2 direct, 3 range)", "SPAM", "SPAM-SUSPECT (1 direct, 0 range)",
      "SPAM-SUSPECT (0 direct, 0 range)", "SPAM (Name Pattern)",
      "legitimate", "Test", "Error", "unknown", "unknown",
    ],
  };
  for (const language of ["de", "en"]) {
    const card = setup(verdictCalls, language);
    assert.deepEqual(rows(card).map((row) => row.children[1].textContent), expected[language]);
    assert.match(rows(card)[0].children[1].className, /spam/);
    assert.match(rows(card)[9].children[1].className, /legitimate/);
    assert.match(card.children[0].children[0].textContent, /var\(--error-color\)/);
    assert.match(card.children[0].children[0].textContent, /var\(--success-color\)/);
  }

  const callers = setup([
    { number: "030123450066", display_number: "+49 30 123450066",
      label: "(DE) 030123450066", location: "Berlin",
      assessment: "blacklist" },
    { number: "02244123456", label: "(DE) 02244123456",
      display: "Petra Beispiel", location: "Bonn" },
    { number: "+4930123450044", display_number: "+49 30 123450044",
      display: "+4930123450044" },
    { number: "123", location: "Berlin" },
  ]);
  assert.deepEqual(rows(callers).map((row) => row.children[0].children.slice(0, 2)
    .map((item) => item.textContent)), [
    ["+49 30 123450066", ""], ["Petra Beispiel", "02244123456"],
    ["+49 30 123450044", ""], ["123", ""],
  ]);

  const realNow = Date.now;
  const now = new Date(2025, 2, 31, 12, 30).getTime();
  Date.now = () => now;
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  const earlier = new Date(now);
  earlier.setDate(earlier.getDate() - 3);
  const calls = [
    { epoch_s: now / 1000, age_s: 500000 },
    { epoch_s: yesterday.getTime() / 1000 },
    { epoch_s: earlier.getTime() / 1000 },
    { epoch_s: 0, age_s: (now - yesterday.getTime()) / 1000 },
    { epoch_s: 0, age_s: 0 },
    { epoch_s: 0, age_s: -1 }, { age_s: null }, { age_s: "125" },
    { age_s: Infinity }, { epoch_s: Infinity },
    { epoch_s: now / 1000 + 300, age_s: -1 },
    { epoch_s: yesterday.getTime() / 1000, age_s: -1 },
  ];
  for (const lang of ["de", "en"]) {
    const times = setup(calls, lang);
    const fmt = (date) => date.toLocaleTimeString(lang, {
      hour: "numeric", minute: "2-digit", hourCycle: lang === "de" ? "h23" : "h12",
    });
    const date = earlier.toLocaleDateString(lang, {
      day: "numeric", month: "numeric", year: "numeric",
    });
    const aged = new Date(now - 500000000);
    const agedDate = aged.toLocaleDateString(lang, {
      day: "numeric", month: "numeric", year: "numeric",
    });
    assert.deepEqual(rows(times).map((row) => row.children[0].children[2].textContent), [
      `${agedDate} ${fmt(aged)}`,
      `${lang === "de" ? "gestern" : "yesterday"} ${fmt(yesterday)}`,
      `${date} ${fmt(earlier)}`,
      `${lang === "de" ? "gestern" : "yesterday"} ${fmt(yesterday)}`,
      `${lang === "de" ? "heute" : "today"} ${fmt(new Date(now))}`,
      "unknown", "unknown", "unknown", "unknown", "unknown",
      `${lang === "de" ? "heute" : "today"} ${fmt(new Date(now))}`,
      `${lang === "de" ? "gestern" : "yesterday"} ${fmt(yesterday)}`,
    ].map((value) => lang === "de" && value === "unknown" ? "unbekannt" : value));
  }

  const matrixDate = new Date("2025-03-28T13:05:00Z");
  Date.now = () => Date.parse("2025-03-31T12:00:00Z");
  const defaultDate = new Intl.DateTimeFormat(undefined, {
    year: "numeric", month: "numeric", day: "numeric", timeZone: "UTC",
  }).format(matrixDate);
  const system12 = new Date("January 1, 2023 22:00:00").toLocaleString().includes("10");
  for (const language of ["de", "en"]) {
    const dateExpected = language === "de"
      ? { language: "28.3.2025", system: defaultDate, DMY: "28.3.2025",
        MDY: "3.28.2025", YMD: "2025.3.28" }
      : { language: "3/28/2025", system: defaultDate, DMY: "28/3/2025",
        MDY: "3/28/2025", YMD: "2025/3/28" };
    const timeExpected = {
      language: language === "de" ? "13:05" : "1:05 PM",
      system: system12 ? "1:05 PM" : "13:05",
      "12": "1:05 PM", "24": "13:05",
    };
    const card = setup([{ epoch_s: matrixDate.getTime() / 1000 }], language);
    for (const dateFormat of Object.keys(dateExpected)) {
      for (const timeFormat of Object.keys(timeExpected)) {
        const previous = card.children[0];
        card.hass = { ...card._hass, config: { time_zone: "UTC" }, locale: {
          language, date_format: dateFormat, time_format: timeFormat, time_zone: "server",
        } };
        assert.notEqual(card.children[0], previous);
        assert.equal(rows(card)[0].children[0].children[2].textContent,
          `${dateExpected[dateFormat]} ${timeExpected[timeFormat]}`);
      }
    }
  }
  const bulgarian = setup([{ epoch_s: matrixDate.getTime() / 1000 }]);
  bulgarian.hass = { ...bulgarian._hass, config: { time_zone: "UTC" }, locale: {
    language: "bg", date_format: "YMD", time_format: "24", time_zone: "server",
  } };
  assert.equal(rows(bulgarian)[0].children[0].children[2].textContent,
    "2025.03.28 13:05");
  bulgarian.hass = { ...bulgarian._hass, locale: {
    ...bulgarian._hass.locale, date_format: "DMY",
  } };
  assert.equal(rows(bulgarian)[0].children[0].children[2].textContent,
    "28.03.2025\u202f\u0433. 13:05");
  Date.now = () => Date.parse("2025-03-31T00:30:00Z");
  const zoned = setup([{ epoch_s: Date.parse("2025-03-30T23:30:00Z") / 1000 }]);
  zoned.hass = { ...zoned._hass, config: { time_zone: "America/Los_Angeles" },
    locale: { language: "en", time_format: "24", time_zone: "server" } };
  assert.equal(rows(zoned)[0].children[0].children[2].textContent, "today 16:30");
  const beforeZoneChange = zoned.children[0];
  zoned.hass = { ...zoned._hass, config: { time_zone: "Europe/Berlin" } };
  assert.notEqual(zoned.children[0], beforeZoneChange);
  assert.equal(rows(zoned)[0].children[0].children[2].textContent, "today 01:30");
  zoned.hass = { ...zoned._hass, config: { time_zone: "UTC" } };
  assert.equal(rows(zoned)[0].children[0].children[2].textContent, "yesterday 23:30");
  zoned.hass = { ...zoned._hass, locale: { ...zoned._hass.locale, time_zone: "local" } };
  const localTime = new Intl.DateTimeFormat("en", {
    hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).format(new Date("2025-03-30T23:30:00Z"));
  const localDay = new Date("2025-03-30T23:30:00Z").toDateString() ===
    new Date("2025-03-31T00:30:00Z").toDateString() ? "today" : "yesterday";
  assert.equal(rows(zoned)[0].children[0].children[2].textContent, `${localDay} ${localTime}`);
  Date.now = realNow;

  const actions = [];
  const callsForActions = [
    { number: "+49123", display_number: "+49 123", assessment: "unknown" },
    { number: "+49124", assessment: "unknown", display: "Alice" },
    { number: "+49125", display_number: "+49 125", assessment: "spam" },
    { number: "anonymous", assessment: "unknown" },
    { number: "+49126", assessment: "legitimate" },
    { number: "+49127", assessment: "unknown", display: "+49 127" },
    { number: "+49128", assessment: "unknown", display: "SPAM: Sales" },
    { number: "+49129", assessment: "spam_list" },
    { number: "+49130", assessment: "blacklist" },
    { number: "+49131", assessment: "name_pattern", display: "Alice" },
  ];
  const card = setup(callsForActions, "en", {}, async (...args) => { actions.push(args); });
  assert.deepEqual(actionButtons(card).map((button) => button.textContent),
    ["\u26a0 Spam", "\u2713 Whitelist", "\u26a0 Spam", "\u26a0 Spam",
      "\u2713 Whitelist", "\u2713 Whitelist", "\u2713 Whitelist"]);
  let request = actionButtons(card)[0].emit("click");
  assert.equal(card._dialog.tag, "dialog");
  assert.equal(card._dialog.modal, true);
  assert.equal(card._dialog.attributes.role, "dialog");
  assert.equal(card._dialog.attributes["aria-modal"], "true");
  assert.equal(card._dialog.attributes["aria-label"], "Report this number as spam: +49 123?");
  assert.equal(document.activeElement, dialogButtons(card)[0]);
  assert.equal(dialogButtons(card)[0].textContent, "Cancel");
  assert.equal(key(card._dialog, "Enter", card._dialog).prevented, true);
  assert.equal(actions.length, 0);
  dialogButtons(card)[1].focus();
  key(card._dialog, "Enter");
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(actions[0], ["phoneblock", "report_spam", {
    number: "+49123", config_entry_id: "entry",
  }]);
  assert.equal(card.event.type, "hass-notification");
  actionButtons(card)[1].emit("click");
  dialogButtons(card)[1].emit("click");
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(actions[1], ["phoneblock", "mark_not_spam", {
    number: "+49125", config_entry_id: "entry",
  }]);
  actionButtons(card)[0].emit("click");
  assert.equal(key(card._dialog, "Escape").prevented, true);
  await Promise.resolve();
  assert.equal(actions.length, 2);

  for (const language of ["en", "de"]) {
    haDialogDefined = language === "de";
    modernDialog = haDialogDefined;
    const test = setup(callsForActions, language, { test_mode: true },
      async (...args) => { actions.push(args); });
    actionButtons(test)[1].emit("click");
    const dialog = test._dialog;
    assert.equal(dialog.tag, haDialogDefined ? "ha-dialog" : "dialog");
    if (haDialogDefined) {
      assert.equal(dialog.open, true);
      assert.match(dialog.accessibleLabel, /whitelist/i);
      assert.equal(dialog.withoutHeader, true);
      dialog.emit("opened");
    } else {
      assert.match(dialog.attributes["aria-label"], /whitelist/i);
    }
    assert.equal(document.activeElement, dialogButtons(test)[0]);
    key(dialog, "Enter");
    assert.equal(actions.length, 2);
    await Promise.resolve();
    assert.equal(test._dialog, null);
    assert.equal(test.event.detail.message, language === "de" ? "Abgebrochen" : "Cancelled");
    actionButtons(test)[1].emit("click");
    dialogButtons(test)[1].emit("click");
    await Promise.resolve();
    assert.equal(actions.length, 2);
    assert.equal(test.event.detail.message, language === "de"
      ? "Testmodus: OK gedr\u00fcckt, nichts gesendet"
      : "Test mode: OK pressed, nothing sent");
    actionButtons(test)[0].emit("click");
    key(test._dialog, "Escape");
    await Promise.resolve();
    assert.equal(test.event.detail.message, language === "de" ? "Abgebrochen" : "Cancelled");
    actionButtons(test)[0].emit("click");
    dialogButtons(test)[0].emit("click");
    await Promise.resolve();
    assert.equal(actions.length, 2);
    actionButtons(test)[0].emit("click");
    test._dialog.emit(haDialogDefined ? "closed" : "close");
    await Promise.resolve();
    assert.equal(test.event.detail.message, language === "de" ? "Abgebrochen" : "Cancelled");
  }
  haDialogDefined = true;
  modernDialog = false;
  const legacy = setup(callsForActions);
  actionButtons(legacy)[0].emit("click");
  assert.match(legacy._dialog.heading, /Report this number as spam/);
  assert.equal(legacy._dialog.children[0].children.length, 1);
  legacy._dialog.emit("opened");
  key(legacy._dialog, "Escape");
  haDialogDefined = false;
  card._hass.states["sensor.calls"].attributes.token_set = false;
  card.render();
  assert.equal(actionButtons(card).length, 0);
  assert.throws(() => card.setConfig({ entity: "sensor.calls", test_mode: "true" }));
  assert.throws(() => card.setConfig({ entity: "sensor.calls", max_rows: 0 }));
  for (const value of [0, -1, 1.5, "2"]) {
    assert.throws(() => card.setConfig({ entity: "sensor.calls", visible_rows: value }));
  }
  assert.throws(() => card.setConfig({ entity: "sensor.calls", show_title: "false" }));
  const many = Array.from({ length: 15 }, (_, i) => ({
    number: String(100 + i), assessment: "unknown",
  }));
  const layout = setup(many, "en", { max_rows: 12, visible_rows: 3, show_title: false });
  const scroll = find(layout, (item) => item.className === "rows-scroll")[0];
  assert.equal(scroll.style.height, "336px");
  assert.equal(rows(layout).length, 12);
  assert.equal(find(layout, (item) => item.className === "title").length, 0);
  assert.match(layout.children[0].children[0].textContent, /overflow-y: auto/);
  actionButtons(layout)[0].emit("click");
  assert.equal(layout._dialog.parent, layout);
  key(layout._dialog, "Escape");
  const noScroll = setup(many, "en", { max_rows: 10, title: "Custom" });
  assert.equal(find(noScroll, (item) => item.className === "rows-scroll").length, 0);
  assert.equal(find(noScroll, (item) => item.className === "title")[0].textContent, "Custom");
  assert.equal(rows(noScroll).length, 10);
  const defaults = new Card();
  defaults.setConfig({ entity: "sensor.calls" });
  defaults.hass = noScroll._hass;
  assert.equal(rows(defaults).length, 10);
  const localeCard = setup([{ epoch_s: 1735732800 }], "en");
  const original = localeCard.children[0];
  localeCard.hass = { ...localeCard._hass, locale: { language: "de-DE" } };
  assert.notEqual(localeCard.children[0], original);

  let resolve;
  let requests = 0;
  const pending = setup([{ number: "+49123", assessment: "unknown" }], "en", {},
    () => { requests++; return new Promise((done) => { resolve = done; }); });
  actionButtons(pending)[0].emit("click");
  const oldDialog = pending._dialog;
  pending.hass = { ...pending._hass, language: "de" };
  assert.equal(pending._dialog, oldDialog);
  dialogButtons(pending)[1].emit("click");
  await Promise.resolve();
  assert.equal(requests, 1);
  assert.equal(actionButtons(pending)[0].disabled, true);
  actionButtons(pending)[0].emit("click");
  assert.equal(requests, 1);
  pending.setConfig({ entity: "sensor.calls", title: "Calls" });
  assert.equal(actionButtons(pending)[0].disabled, true);
  resolve();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(actionButtons(pending)[0].disabled, false);

  const shadowRoot = { activeElement: null };
  const focusCard = setup([{ number: "+49123", assessment: "unknown" }]);
  focusCard.getRootNode = () => shadowRoot;
  const trigger = actionButtons(focusCard)[0];
  trigger.focus();
  trigger.emit("click");
  key(focusCard._dialog, "Escape", focusCard._dialog);
  assert.equal(shadowRoot.activeElement, trigger);
  trigger.emit("click");
  focusCard.hass = { ...focusCard._hass, language: "de" };
  key(focusCard._dialog, "Escape", focusCard._dialog);
  assert.notEqual(actionButtons(focusCard)[0], trigger);
  assert.equal(shadowRoot.activeElement, actionButtons(focusCard)[0]);
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
