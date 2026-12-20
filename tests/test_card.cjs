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
  removeEventListener(name, callback) {
    this.listeners[name] = (this.listeners[name] || []).filter((item) => item !== callback);
  }
  dispatchEvent(event) { this.event = event; }
  emit(name, event = {}) {
    for (const callback of this.listeners[name] || []) callback(event);
  }
  getRootNode() { return this.parent ? this.parent.getRootNode() : document; }
  focus() { this.getRootNode().activeElement = this; }
  showModal() { this.modal = true; }
  attachShadow() {
    const root = new Element("#shadow-root");
    root.activeElement = null;
    root.getRootNode = () => root;
    this.shadowRoot = root;
    return root;
  }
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
    ...[...(element.shadowRoot ? [element.shadowRoot] : []), ...element.children]
      .flatMap((child) => find(child, predicate)),
  ];
}
function rows(card) { return find(card, (item) => item.className === "row"); }
function primary(row) { return row.children[0].children[0]; }
function details(row) {
  const [when, number] = row.children[0].children[1].children;
  return `${when.textContent}|${number.textContent}`;
}
function time(row) { return details(row).split("|")[0]; }
function actionButtons(card) {
  return rows(card).flatMap((row) => row.children.filter((item) => item.tag === "button"));
}
function connection(data) {
  return {
    data,
    subscriptions: 0,
    subscribeMessage(callback, message) {
      this.subscriptions++;
      this.callback = callback;
      this.message = message;
      this.unsubscribed = false;
      if (this.error) return Promise.reject(this.error);
      if (this.data) callback(this.data);
      return Promise.resolve(() => { this.unsubscribed = true; });
    },
  };
}
function setup(calls, language = "en", config = {}, callService = async () => {}) {
  const card = new Card();
  card.setConfig({ max_rows: 30, ...config });
  card.hass = {
    language,
    connection: connection({
      available: true, calls, token_set: true, device_id: "device",
    }),
    callService,
  };
  return card;
}
function push(card, changes) {
  const target = card._hass.connection;
  target.data = { ...target.data, ...changes };
  target.callback(target.data);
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
  {
  const contactCalls = [
    { number: "123", assessment: "unknown" },
    { number: "124", assessment: "suspect" },
    { number: "125", assessment: "error" },
    { number: "126", assessment: "spam" },
    { number: "127", assessment: "spam_list" },
    { number: "128", assessment: "blacklist" },
    { number: "129", assessment: "name_pattern" },
    { number: "130", assessment: "legitimate" },
    { number: "131", assessment: "unknown", display: "Alice" },
    { number: "anonymous", assessment: "unknown" },
  ];
  const contacts = setup(contactCalls);
  const contactButtons = () => actionButtons(contacts)
    .filter((button) => button._phoneblockAction === "contact");
  assert.equal(contactButtons().length, 0);
  push(contacts, { phonebook_available: true, token_set: false });
  assert.equal(contactButtons().length, 6);
  for (const token of [false, true]) {
    push(contacts, { token_set: token });
    for (let i = 0; i < 6; i++) {
      contactButtons()[i].emit("click");
      assert.equal(find(contacts._dialog, (item) => item.className === "contact-warning").length,
        token && i >= 3 ? 1 : 0);
      assert.equal(contacts.shadowRoot.activeElement, dialogButtons(contacts)[0]);
      dialogButtons(contacts)[0].emit("click");
    }
  }
  const requests = [];
  contacts._hass.connection.sendMessagePromise = async (request) => {
    requests.push(request);
    if (requests.length === 1) throw { code: "no_phonebook" };
    if (request.type === "phoneblock/phonebooks") return {
      selected: "0", phonebooks: [
        { id: 0, name: "Online", writable: false },
        { id: 1, name: "Home", writable: true },
      ],
    };
    return {};
  };
  contactButtons()[0].emit("click");
  const dialog = contacts._dialog;
  const nameInput = find(dialog, (item) => item.tag === "input" && item.type === "text")[0];
  dialogButtons(contacts)[1].emit("click");
  assert.equal(requests.length, 0);
  assert.match(find(dialog, (item) => item.className === "contact-error")[0].textContent, /name/i);
  nameInput.value = "Alice";
  dialogButtons(contacts)[1].emit("click");
  await new Promise(setImmediate);
  assert.equal(requests[0].type, "phoneblock/contact/add");
  assert.equal(requests[1].type, "phoneblock/phonebooks");
  const picker = find(dialog, (item) => item.tag === "select")[1];
  assert.equal(picker.children[0].disabled, true);
  assert.match(picker.children[0].textContent, /read-only/);
  assert.equal(picker.value, "1");
  dialogButtons(contacts)[1].emit("click");
  await new Promise(setImmediate);
  assert.equal(requests[2].phonebook_id, "1");
  assert.equal(requests[2].phonebook_name, "Home");
  assert.equal(contacts._dialog, null);
  assert.equal(contacts.event.detail.message, "Contact added");

  contacts._hass.connection.sendMessagePromise = async () => { throw { code: "tr064" }; };
  contactButtons()[0].emit("click");
  find(contacts._dialog, (item) => item.tag === "input" && item.type === "text")[0].value = "A";
  dialogButtons(contacts)[1].emit("click");
  await new Promise(setImmediate);
  assert.match(find(contacts._dialog, (item) => item.className === "contact-error")[0].textContent,
    /Fritz!Box/);
  assert.equal(dialogButtons(contacts)[1].disabled, false);
  dialogButtons(contacts)[0].emit("click");

  // A name from a phonebook, even one that looks like a spam marker, is no
  // row for "+ Contact".
  const named = setup([{ number: "140", assessment: "unknown", display: "Spam Repair" }]);
  push(named, { phonebook_available: true });
  assert.equal(actionButtons(named)
    .filter((button) => button._phoneblockAction === "contact").length, 0);

  // Enter submits only from the name field or Save, not from the type list.
  const sent = [];
  contacts._hass.connection.sendMessagePromise = async (request) => { sent.push(request); };
  contactButtons()[0].emit("click");
  const enterDialog = contacts._dialog;
  const enterName = find(enterDialog, (item) => item.tag === "input" && item.type === "text")[0];
  enterName.value = "B";
  const typeSelect = find(enterDialog, (item) => item.tag === "select")[0];
  assert.equal(key(enterDialog, "Enter", typeSelect).prevented, undefined);
  await new Promise(setImmediate);
  assert.equal(sent.length, 0);
  assert.equal(key(enterDialog, "Enter", enterName).prevented, true);
  await new Promise(setImmediate);
  assert.equal(sent.length, 1);
  assert.equal(contacts._dialog, null);

  // Closed while a save runs: The dialog ends after the save and the error
  // still reaches the user.
  let reject;
  contacts._hass.connection.sendMessagePromise = () => new Promise((_, no) => { reject = no; });
  contactButtons()[0].emit("click");
  const closing = contacts._dialog;
  find(closing, (item) => item.tag === "input" && item.type === "text")[0].value = "C";
  dialogButtons(contacts)[1].emit("click");
  closing.emit("closed");
  assert.equal(contacts._dialog, closing);
  reject({ code: "tr064" });
  await new Promise(setImmediate);
  assert.equal(contacts._dialog, null);
  assert.match(contacts.event.detail.message, /Fritz!Box/);

  const testContact = setup([contactCalls[0]], "en", { test_mode: true });
  push(testContact, { phonebook_available: true });
  testContact._hass.connection.sendMessagePromise = () => { throw new Error("Sent in test mode"); };
  actionButtons(testContact).find((button) => button._phoneblockAction === "contact").emit("click");
  find(testContact._dialog, (item) => item.tag === "input" && item.type === "text")[0].value = "A";
  dialogButtons(testContact)[1].emit("click");
  assert.match(testContact.event.detail.message, /nothing sent/);
  }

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
      "Legitim", "Test", "Fehler", "Unbekannt", "Unbekannt",
    ],
    en: [
      "SPAM (blocklist, range)", "SPAM (blocklist, number)",
      "SPAM (blacklist, range)", "SPAM (blacklist, number)",
      "SPAM (2 direct, 3 range)", "SPAM", "SPAM-SUSPECT (1 direct, 0 range)",
      "SPAM-SUSPECT (0 direct, 0 range)", "SPAM (Name Pattern)",
      "Legitimate", "Test", "Error", "Unknown", "Unknown",
    ],
  };
  for (const [language, empty] of [["de", "Noch keine Anrufe"], ["en", "No calls yet"]]) {
    const messages = find(setup([], language), (item) => item.className === "message");
    assert.deepEqual(messages.map((item) => item.textContent), [empty]);
  }
  for (const language of ["de", "en"]) {
    const card = setup(verdictCalls, language);
    assert.deepEqual(rows(card).map((row) => primary(row).textContent), expected[language]);
    for (const index of [0, 1, 2, 3, 4, 5, 6, 7, 8]) {
      assert.equal(primary(rows(card)[index]).className, "name spam");
    }
    assert.equal(primary(rows(card)[9]).className, "name legitimate");
    for (const index of [10, 11, 12, 13]) {
      const row = rows(card)[index];
      const unknown = primary(row).textContent === (language === "de" ? "Unbekannt" : "Unknown");
      assert.equal(primary(row).className,
        unknown ? "name secondary unknown" : "name secondary");
    }
    assert.equal(find(card, (item) => item.className?.includes("badge")).length, 0);
    assert.match(card.shadowRoot.children[0].children[0].textContent, /var\(--error-color\)/);
    assert.match(card.shadowRoot.children[0].children[0].textContent, /var\(--success-color\)/);
  }

  for (const [language, verdict, noId] of [["de", "Abgewiesen", "unterdr\u00fcckte Rufnummer"],
    ["en", "Rejected", "no caller ID"]]) {
    const anonymous = setup([{ number: "", assessment: "anonymous", epoch_s: 1 },
      { number: "Anonymous", assessment: "unknown", epoch_s: 1 }], language);
    const first = rows(anonymous)[0];
    assert.equal(primary(first).textContent, verdict);
    // Grey cross: rejected, but not rated as spam.
    assert.equal(primary(first).className, "name secondary rejected");
    assert.match(details(first), new RegExp(`\\|${noId}$`));
    assert.match(details(rows(anonymous)[1]), new RegExp(`\\|${noId}$`));
    assert.equal(primary(rows(anonymous)[1]).className.includes("anonymous"), false);
  }

  // A contact with a real number keeps a name that is also a privacy word.
  const privateContact = setup([{ number: "+4930765432", display: "Private",
    assessment: "unknown", epoch_s: 1 }], "en");
  assert.equal(primary(rows(privateContact)[0]).textContent, "Private");
  assert.equal(primary(rows(privateContact)[0]).className, "name contact");
  assert.equal(actionButtons(privateContact).length, 0);

  // A display name such as "Anonymous" is not a contact for a withheld caller.
  for (const call of [{ number: "", display: "Anonymous", assessment: "anonymous" },
    { number: "anonymous", display: "Anonymous", assessment: "unknown" }]) {
    const named = setup([{ ...call, epoch_s: 1 }], "en");
    assert.notEqual(primary(rows(named)[0]).textContent, "Anonymous");
    assert.equal(primary(rows(named)[0]).className.includes("contact"), false);
  }

  const callers = setup([
    { number: "030123450066", display_number: "+49 30 123450066",
      label: "(DE) 030123450066", location: "Berlin",
      assessment: "blacklist" },
    { number: "02244123456", label: "(DE) 02244123456", assessment: "spam_list",
      display: "Petra Beispiel", location: "Bonn" },
    { number: "+4930123450044", display_number: "+49 30 123450044",
      display: "+4930123450044" },
    { number: "123", location: "Berlin" },
  ]);
  assert.deepEqual(rows(callers).map((row) => [
    row.children[0].children[0].textContent, details(row)]), [
    ["SPAM (blacklist, number)", "unknown|+49 30 123450066"],
    ["Petra Beispiel", "unknown|02244123456"],
    ["Unknown", "unknown|+49 30 123450044"], ["Unknown", "unknown|123"],
  ]);
  assert.equal(primary(rows(callers)[1]).className, "name contact");
  const markers = setup([
    { display: "SPAM: Sales", assessment: "unknown" },
    { display: " \tspam_Sales", assessment: "suspect" },
    { display: "SPAM\nSales", assessment: "unknown" },
    { display: "Sales", assessment: "name_pattern" },
    { display: "Spammer", assessment: "unknown" },
    { display: "\u00a0SPAM: Sales", assessment: "unknown" },
  ]);
  assert.deepEqual(rows(markers).map((row) => [primary(row).className, primary(row).textContent]), [
    ["name spam", "SPAM"],
    ["name spam", "SPAM-SUSPECT (0 direct, 0 range)"],
    ["name spam", "SPAM"],
    ["name spam", "SPAM (Name Pattern)"],
    ["name contact", "Spammer"],
    ["name contact", "\u00a0SPAM: Sales"],
  ]);
  assert.equal(find(rows(callers)[1], (item) => item.className?.includes("badge")).length, 0);
  assert.match(callers.shadowRoot.children[0].children[0].textContent, /text-overflow: ellipsis/);
  assert.match(callers.shadowRoot.children[0].children[0].textContent,
    /button \{ flex: none; min-height: 44px/);

  for (const testMode of [false, true]) {
    const links = setup([
      { number: "+4930123", display_number: "+49 30 123", display: "SPAM: Sales",
        assessment: "spam" },
      { number: "123", display: "123", assessment: "legitimate" },
      { number: "456", display: "Jane Doe", assessment: "legitimate" },
      { number: "789", display: "Sales", assessment: "name_pattern" },
      { number: "**622", display: "SPAM", assessment: "spam" },
      { number: "*21#", assessment: "unknown" },
      { number: "+", assessment: "unknown" },
      { number: "0123", display: "  ", assessment: "unknown" },
      { number: "0124", display: "  spam_Sales", assessment: "unknown" },
      { number: "0125", display: "Spammer", assessment: "unknown" },
      { number: "123#", display: "SPAM", assessment: "spam" },
      { number: "0800*5", display: "Sales", assessment: "name_pattern" },
      { number: "+4930123456", display: "+4930123456", assessment: "unknown" },
      { number: "030123456", assessment: "unknown" },
      { number: "123\n", assessment: "unknown" },
    ], "en", { test_mode: testMode });
    const numbers = rows(links).map((row) => row.children[0].children[1].children[1]);
    assert.deepEqual(numbers.map((number) => number.tag),
      ["a", "a", "span", "a", "span", "span", "span", "a", "a", "span",
        "span", "span", "a", "a", "span"]);
    assert.equal(numbers[12].attributes.href,
      "https://phoneblock.net/phoneblock/nums/%2B4930123456");
    assert.equal(numbers[13].attributes.href, "https://phoneblock.net/phoneblock/nums/030123456");
    assert.equal(numbers[0].textContent, "+49 30 123");
    assert.equal(numbers[0].attributes.href, "https://phoneblock.net/phoneblock/nums/%2B4930123");
    assert.equal(numbers[0].attributes.target, "_blank");
    assert.equal(numbers[0].attributes.rel, "noopener noreferrer");
    const event = { stopPropagation() { this.stopped = true; } };
    numbers[0].emit("click", event);
    assert.equal(event.stopped, true);
    const css = links.shadowRoot.children[0].children[0].textContent;
    assert.match(css, /color: var\(--primary-color\)/);
    assert.match(css, /text-decoration: underline/);
    assert.match(css, /:focus-visible/);
  }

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
      hour: "2-digit", minute: "2-digit", hourCycle: lang === "de" ? "h23" : "h12",
    });
    const date = earlier.toLocaleDateString(lang, {
      day: "2-digit", month: "2-digit",
    });
    const aged = new Date(now - 500000000);
    const agedDate = aged.toLocaleDateString(lang, {
      day: "2-digit", month: "2-digit",
    });
    assert.deepEqual(rows(times).map(time), [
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
    month: "2-digit", day: "2-digit", timeZone: "UTC",
  }).format(matrixDate);
  const system12 = new Date("January 1, 2023 22:00:00").toLocaleString().includes("10");
  for (const language of ["de", "en"]) {
    const dateExpected = language === "de"
      ? { language: "28.03.", system: defaultDate, DMY: "28.03.",
        MDY: "03.28.", YMD: "03.28." }
      : { language: "03/28", system: defaultDate, DMY: "28/03",
        MDY: "03/28", YMD: "03/28" };
    const timeExpected = {
      language: language === "de" ? "13:05" : "01:05 PM",
      system: system12 ? "01:05 PM" : "13:05",
      "12": "01:05 PM", "24": "13:05",
    };
    const card = setup([{ epoch_s: matrixDate.getTime() / 1000 }], language);
    for (const dateFormat of Object.keys(dateExpected)) {
      for (const timeFormat of Object.keys(timeExpected)) {
        const previous = card.shadowRoot.children[0];
        card.hass = { ...card._hass, config: { time_zone: "UTC" }, locale: {
          language, date_format: dateFormat, time_format: timeFormat, time_zone: "server",
        } };
        assert.notEqual(card.shadowRoot.children[0], previous);
        assert.equal(time(rows(card)[0]),
          `${dateExpected[dateFormat]} ${timeExpected[timeFormat]}`);
      }
    }
  }
  const bulgarian = setup([{ epoch_s: matrixDate.getTime() / 1000 }]);
  const arabic = setup([{ epoch_s: matrixDate.getTime() / 1000 }]);
  arabic.hass = { ...arabic._hass, config: { time_zone: "UTC" }, locale: {
    language: "ar-EG", date_format: "language", time_format: "language", time_zone: "server",
  } };
  const arabicDate = new Intl.DateTimeFormat("ar-EG", {
    month: "2-digit", day: "2-digit", timeZone: "UTC",
  }).format(matrixDate);
  const arabicTime = new Intl.DateTimeFormat("ar-EG", {
    hour: "2-digit", minute: "2-digit", hourCycle: "h12", timeZone: "UTC",
  }).format(matrixDate);
  assert.equal(time(rows(arabic)[0]), `${arabicDate} ${arabicTime}`);
  const DateTimeFormat = Intl.DateTimeFormat;
  try {
    Intl.DateTimeFormat = function(locale, options) {
      return new DateTimeFormat(locale === undefined ? "ar-MA" : locale, options);
    };
    const system = setup([{ epoch_s: matrixDate.getTime() / 1000 }]);
    system.hass = { ...system._hass, config: { time_zone: "UTC" }, locale: {
      language: "en", date_format: "language", time_format: "system", time_zone: "server",
    } };
    assert.equal(time(rows(system)[0]), "03/28 13:05");
  } finally {
    Intl.DateTimeFormat = DateTimeFormat;
  }
  bulgarian.hass = { ...bulgarian._hass, config: { time_zone: "UTC" }, locale: {
    language: "bg", date_format: "YMD", time_format: "24", time_zone: "server",
  } };
  assert.equal(time(rows(bulgarian)[0]), "03.28 13:05");
  bulgarian.hass = { ...bulgarian._hass, locale: {
    ...bulgarian._hass.locale, date_format: "DMY",
  } };
  assert.equal(time(rows(bulgarian)[0]), "28.03 13:05");
  const previousYear = setup([{ epoch_s: Date.parse("2024-12-28T13:05:00Z") / 1000 }], "de");
  previousYear.hass = { ...previousYear._hass, config: { time_zone: "UTC" }, locale: {
    language: "de", date_format: "YMD", time_format: "24", time_zone: "server",
  } };
  assert.equal(time(rows(previousYear)[0]), "2024.12.28 13:05");
  previousYear.hass = { ...previousYear._hass,
    locale: { ...previousYear._hass.locale, date_format: "language" } };
  assert.equal(time(rows(previousYear)[0]), "28.12.2024 13:05");
  const agedCall = { age_s: 120, epoch_s: 1 };
  const anchored = setup([agedCall], "en");
  anchored.hass = { ...anchored._hass, config: { time_zone: "UTC" },
    locale: { time_zone: "server" } };
  assert.equal(time(rows(anchored)[0]), "today 11:58 AM");
  Date.now = () => Date.parse("2025-03-31T12:05:00Z");
  anchored.hass = { ...anchored._hass,
    locale: { time_format: "24", time_zone: "server" } };
  assert.equal(time(rows(anchored)[0]), "today 11:58");
  Date.now = () => Date.parse("2025-03-31T12:04:00Z");
  push(anchored, {});
  assert.equal(time(rows(anchored)[0]), "today 12:02");
  Date.now = () => Date.parse("2025-03-31T12:05:00Z");
  push(anchored, { fetched_at: Date.parse("2025-03-31T12:00:00Z") / 1000 });
  assert.equal(time(rows(anchored)[0]), "today 11:58");
  Date.now = () => Date.parse("2025-03-31T12:10:00Z");
  push(anchored, { token_set: false });
  assert.equal(time(rows(anchored)[0]), "today 11:58");
  Date.now = () => Date.parse("2025-03-31T00:30:00Z");
  const zoned = setup([{ epoch_s: Date.parse("2025-03-30T23:30:00Z") / 1000 }]);
  zoned.hass = { ...zoned._hass, config: { time_zone: "America/Los_Angeles" },
    locale: { language: "en", time_format: "24", time_zone: "server" } };
  assert.equal(time(rows(zoned)[0]), "today 16:30");
  const beforeZoneChange = zoned.shadowRoot.children[0];
  zoned.hass = { ...zoned._hass, config: { time_zone: "Europe/Berlin" } };
  assert.notEqual(zoned.shadowRoot.children[0], beforeZoneChange);
  assert.equal(time(rows(zoned)[0]), "today 01:30");
  zoned.hass = { ...zoned._hass, config: { time_zone: "UTC" } };
  assert.equal(time(rows(zoned)[0]), "yesterday 23:30");
  zoned.hass = { ...zoned._hass, locale: { ...zoned._hass.locale, time_zone: "local" } };
  const localTime = new Intl.DateTimeFormat("en", {
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).format(new Date("2025-03-30T23:30:00Z"));
  const localDay = new Date("2025-03-30T23:30:00Z").toDateString() ===
    new Date("2025-03-31T00:30:00Z").toDateString() ? "today" : "yesterday";
  assert.equal(time(rows(zoned)[0]), `${localDay} ${localTime}`);
  Date.now = () => Date.parse("2025-01-01T00:30:00Z");
  const yearZone = setup([{ epoch_s: Date.parse("2024-12-29T12:00:00Z") / 1000 }]);
  yearZone.hass = { ...yearZone._hass, config: { time_zone: "America/Los_Angeles" },
    locale: { language: "en", time_format: "24", time_zone: "server" } };
  assert.equal(time(rows(yearZone)[0]), "12/29 04:00");
  yearZone.hass = { ...yearZone._hass, config: { time_zone: "UTC" } };
  assert.equal(time(rows(yearZone)[0]), "12/29/2024 12:00");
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
  // Suppressed numbers never get a button or a link, whatever the verdict.
  const hidden = setup(["", "anonymous", "Withheld", "PRIVATE", "unknown"].flatMap(
    (number) => [
      { number, assessment: "anonymous" }, { number, assessment: "unknown" },
      { number, assessment: "spam" },
    ]), "en");
  assert.equal(actionButtons(hidden).length, 0);
  assert.equal(find(hidden, (item) => item.tag === "a").length, 0);
  for (const row of rows(hidden)) assert.match(details(row), /\|no caller ID$/);

  let request = actionButtons(card)[0].emit("click");
  assert.equal(card._dialog.tag, "dialog");
  assert.equal(card._dialog.modal, true);
  assert.equal(card._dialog.attributes.role, "dialog");
  assert.equal(card._dialog.attributes["aria-modal"], "true");
  assert.equal(card._dialog.attributes["aria-label"], "Report this number as spam: +49 123?");
  assert.equal(card.shadowRoot.activeElement, dialogButtons(card)[0]);
  assert.equal(dialogButtons(card)[0].textContent, "Cancel");
  assert.equal(key(card._dialog, "Enter", card._dialog).prevented, true);
  assert.equal(actions.length, 0);
  dialogButtons(card)[1].focus();
  key(card._dialog, "Enter");
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(actions[0], ["phoneblock", "report_spam", {
    number: "+49123", device_id: "device",
  }]);
  assert.equal(card.event.type, "hass-notification");
  actionButtons(card)[1].emit("click");
  dialogButtons(card)[1].emit("click");
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(actions[1], ["phoneblock", "add_to_whitelist", {
    number: "+49125", device_id: "device",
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
    assert.equal(test.shadowRoot.activeElement, dialogButtons(test)[0]);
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
  push(card, { token_set: false });
  assert.equal(actionButtons(card).length, 0);
  assert.throws(() => card.setConfig({ test_mode: "true" }));
  assert.throws(() => card.setConfig({ max_rows: 0 }));
  for (const value of [0, -1, 1.5, "2"]) {
    assert.throws(() => card.setConfig({ visible_rows: value }));
  }
  assert.throws(() => card.setConfig({ hide_title: "true" }));
  const many = Array.from({ length: 15 }, (_, i) => ({
    number: String(100 + i), assessment: "unknown",
  }));
  const layout = setup(many, "en", { max_rows: 12, visible_rows: 3, hide_title: true });
  const scroll = find(layout, (item) => item.className === "rows-scroll")[0];
  assert.equal(scroll.style.height, "240px");
  assert.equal(rows(layout).length, 12);
  assert.equal(find(layout, (item) => item.className === "title").length, 0);
  assert.match(layout.shadowRoot.children[0].children[0].textContent, /overflow-y: auto/);
  let observer;
  global.ResizeObserver = class {
    constructor(callback) { this.callback = callback; this.observed = []; observer = this; }
    observe(element) { this.observed.push(element); }
    disconnect() { this.disconnected = true; }
  };
  const measured = setup(many, "en", { visible_rows: 3 });
  const measuredScroll = find(measured, (item) => item.className === "rows-scroll")[0];
  assert.equal(observer.observed.length, 3);
  observer.observed.forEach((row, index) => {
    row.getBoundingClientRect = () => ({ height: [60, 75.5, 90][index] });
  });
  observer.callback();
  assert.equal(measuredScroll.style.height, "225.5px");
  const oldObserver = observer;
  measured.render();
  assert.equal(oldObserver.disconnected, true);
  measured.disconnectedCallback();
  assert.equal(observer.disconnected, true);
  delete global.ResizeObserver;
  const resizeObservers = [];
  global.ResizeObserver = class {
    constructor(callback) { this.callback = callback; resizeObservers.push(this); }
    observe(element) { this.target = element; }
    disconnect() { this.disconnected = true; }
  };
  const fonts = new Element();
  document.fonts = fonts;
  const aligned = setup([{ number: "123" }, { number: "456" }]);
  const spans = find(aligned, (item) => item.className === "time");
  let widths = [30, 45];
  spans.forEach((span, index) => {
    span.getBoundingClientRect = () => ({
      width: Math.max(widths[index], parseFloat(span.style.minWidth) || 0),
    });
  });
  const timeObserver = resizeObservers[0];
  timeObserver.callback([{ contentRect: { width: 300 } }]);
  assert.deepEqual(spans.map((span) => span.style.minWidth), ["45px", "45px"]);
  widths = [60, 35];
  timeObserver.callback([{ contentRect: { width: 250 } }]);
  assert.deepEqual(spans.map((span) => span.style.minWidth), ["60px", "60px"]);
  widths = [20, 25];
  timeObserver.callback([{ contentRect: { width: 250 } }]);
  assert.deepEqual(spans.map((span) => span.style.minWidth), ["60px", "60px"]);
  fonts.emit("loadingdone");
  assert.deepEqual(spans.map((span) => span.style.minWidth), ["25px", "25px"]);
  aligned.disconnectedCallback();
  assert.equal(timeObserver.disconnected, true);
  assert.equal(fonts.listeners.loadingdone.length, 0);
  delete document.fonts;
  delete global.ResizeObserver;
  actionButtons(layout)[0].emit("click");
  assert.equal(layout._dialog.parent, layout.shadowRoot);
  key(layout._dialog, "Escape");
  const noScroll = setup(many, "en", { max_rows: 10, title: "Custom" });
  assert.equal(find(noScroll, (item) => item.className === "rows-scroll").length, 0);
  assert.equal(find(noScroll, (item) => item.className === "title")[0].textContent, "Custom");
  assert.equal(rows(noScroll).length, 10);
  const defaults = new Card();
  defaults.setConfig({});
  defaults.hass = noScroll._hass;
  assert.equal(rows(defaults).length, 10);
  const localeCard = setup([{ epoch_s: 1735732800 }], "en");
  const original = localeCard.shadowRoot.children[0];
  localeCard.hass = { ...localeCard._hass, locale: { language: "de-DE" } };
  assert.notEqual(localeCard.shadowRoot.children[0], original);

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
  pending.setConfig({ title: "Calls" });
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
  assert.equal(focusCard.shadowRoot.activeElement, trigger);
  trigger.emit("click");
  focusCard.hass = { ...focusCard._hass, language: "de" };
  key(focusCard._dialog, "Escape", focusCard._dialog);
  assert.notEqual(actionButtons(focusCard)[0], trigger);
  assert.equal(focusCard.shadowRoot.activeElement, actionButtons(focusCard)[0]);
  actionButtons(focusCard)[0].emit("click");
  push(focusCard, { calls: [{ number: "+49123", assessment: "spam" }] });
  key(focusCard._dialog, "Escape", focusCard._dialog);
  assert.equal(shadowRoot.activeElement, focusCard);
  assert.equal(focusCard.attributes.tabindex, "-1");
  const mixed = setup([
    { number: "+49123", assessment: "unknown" },
    { number: "+49123", assessment: "spam" },
  ]);
  mixed.getRootNode = () => shadowRoot;
  actionButtons(mixed)[1].emit("click");
  push(mixed, { calls: [{ number: "+49123", assessment: "spam" },
    { number: "+49123", assessment: "unknown" }] });
  key(mixed._dialog, "Escape", mixed._dialog);
  assert.equal(mixed.shadowRoot.activeElement, actionButtons(mixed)[0]);

  // Data comes from the subscription, not from an entity.
  const message = (card) => find(card, (item) => item.className === "message")[0]?.textContent;
  const sub = setup([{ number: "+49123", assessment: "unknown" }]);
  const link = sub._hass.connection;
  assert.deepEqual(link.message, { type: "phoneblock/calls/subscribe" });
  assert.equal(link.subscriptions, 1);
  sub.hass = { ...sub._hass, language: "en" };
  assert.equal(link.subscriptions, 1);
  push(sub, { available: false, device_id: null });
  assert.equal(message(sub), "Unavailable");
  push(sub, { available: true, device_id: "device" });
  assert.equal(rows(sub).length, 1);
  // An invalidated implicit selection subscribes once more.
  link.error = { code: "device_required" };
  link.callback({ error: "device_required" });
  assert.equal(link.subscriptions, 2);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(message(sub), "Choose a PhoneBlock device in the card settings");
  assert.equal(rows(sub).length, 0);
  assert.equal(link.subscriptions, 2);
  delete link.error;
  sub.setConfig({ max_rows: 30, device: "device-1" });
  assert.equal(link.subscriptions, 3);
  assert.deepEqual(link.message,
    { type: "phoneblock/calls/subscribe", device_id: "device-1" });
  await Promise.resolve();
  sub.disconnectedCallback();
  await Promise.resolve();
  assert.equal(link.unsubscribed, true);
  sub.connectedCallback();
  assert.equal(link.subscriptions, 4);
  const stale = link.callback;
  sub.setConfig({ max_rows: 30 });
  stale({ available: true, calls: [], token_set: true });
  assert.equal(rows(sub).length, 1);
  assert.throws(() => sub.setConfig({ device: 5 }));
  assert.deepEqual(Card.getStubConfig(), { max_rows: 10 });
  document.documentElement = { lang: "en" };
  assert.deepEqual(Card.getConfigForm().schema[0],
    { name: "device", selector: { device: { integration: "phoneblock" } } });

  const waiting = new Card();
  waiting.setConfig({});
  waiting.hass = { language: "de", connection: connection(null) };
  assert.equal(message(waiting), "Wird geladen \u2026");
  for (const [code, text] of [["device_required",
    "Choose a PhoneBlock device in the card settings"], ["not_found", "Unavailable"]]) {
    const failing = new Card();
    failing.setConfig({});
    const link = connection(null);
    link.error = { code };
    failing.hass = { language: "en", connection: link };
    await Promise.resolve();
    await Promise.resolve();
    assert.equal(message(failing), text);
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
