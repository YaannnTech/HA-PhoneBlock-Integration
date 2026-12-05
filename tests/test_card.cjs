const assert = require("node:assert/strict");

class Element {
  constructor(tag = "") {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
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
  focus() { document.activeElement = this; }
  showModal() { this.modal = true; }
}
global.HTMLElement = Element;
global.document = { createElement: (tag) => new Element(tag), activeElement: null };
global.window = {};
global.CustomEvent = class {
  constructor(type, options) { this.type = type; Object.assign(this, options); }
};
let Card;
let haDialogDefined = false;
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
function key(dialog, keyName) {
  const event = {
    key: keyName,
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
    { number: "030123450066", label: "(DE) 030123450066", location: "Berlin",
      assessment: "blacklist" },
    { number: "02244123456", display: "Petra Beispiel", location: "Bonn" },
    { number: "+4930123450044" },
    { number: "123", location: "Berlin" },
  ]);
  assert.deepEqual(rows(callers).map((row) => row.children[0].children.slice(0, 2)
    .map((item) => item.textContent)), [
    ["Berlin", "(DE) 030123450066"], ["Petra Beispiel", "02244123456"],
    ["", "+4930123450044"], ["Berlin", "123"],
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
  ];
  for (const lang of ["de", "en"]) {
    const times = setup(calls, lang);
    const fmt = (date) => date.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
    const date = earlier.toLocaleDateString(lang, { day: "numeric", month: "numeric" });
    assert.deepEqual(rows(times).map((row) => row.children[0].children[2].textContent), [
      `${lang === "de" ? "heute" : "today"} ${fmt(new Date(now))}`,
      `${lang === "de" ? "gestern" : "yesterday"} ${fmt(yesterday)}`,
      `${date} ${fmt(earlier)}`,
      `${lang === "de" ? "gestern" : "yesterday"} ${fmt(yesterday)}`,
      `${lang === "de" ? "heute" : "today"} ${fmt(new Date(now))}`,
      "unknown", "unknown", "unknown", "unknown", "unknown",
    ].map((value) => lang === "de" && value === "unknown" ? "unbekannt" : value));
  }
  Date.now = realNow;

  const actions = [];
  const callsForActions = [
    { number: "+49123", assessment: "unknown" },
    { number: "+49124", assessment: "unknown", display: "Alice" },
    { number: "+49125", assessment: "spam" },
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
  assert.equal(document.activeElement, dialogButtons(card)[0]);
  assert.equal(dialogButtons(card)[0].textContent, "Cancel");
  dialogButtons(card)[1].focus();
  assert.equal(key(card._dialog, "Enter").prevented, true);
  assert.equal(actions.length, 0);
  dialogButtons(card)[1].emit("click");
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
  assert.equal(actions[1][1], "mark_not_spam");
  actionButtons(card)[0].emit("click");
  assert.equal(key(card._dialog, "Escape").prevented, true);
  await Promise.resolve();
  assert.equal(actions.length, 2);

  for (const language of ["en", "de"]) {
    haDialogDefined = language === "de";
    const test = setup(callsForActions, language, { test_mode: true },
      async (...args) => { actions.push(args); });
    actionButtons(test)[1].emit("click");
    const dialog = test._dialog;
    assert.equal(dialog.tag, haDialogDefined ? "ha-dialog" : "dialog");
    if (haDialogDefined) {
      assert.equal(dialog.open, true);
      dialog.emit("opened");
    }
    assert.equal(document.activeElement, dialogButtons(test)[0]);
    key(dialog, "Enter");
    assert.equal(actions.length, 2);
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
  haDialogDefined = false;
  card._hass.states["sensor.calls"].attributes.token_set = false;
  card.render();
  assert.equal(actionButtons(card).length, 0);
  assert.throws(() => card.setConfig({ entity: "sensor.calls", test_mode: "true" }));
  assert.throws(() => card.setConfig({ entity: "sensor.calls", max_rows: 0 }));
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
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
