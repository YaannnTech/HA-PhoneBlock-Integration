const assert = require("node:assert/strict");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
  }
  append(...elements) { this.children.push(...elements); }
  replaceChildren(...elements) { this.children = elements; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  dispatchEvent(event) { this.event = event; }
}
global.HTMLElement = Element;
global.document = { createElement: () => new Element() };
global.window = { confirm: () => true };
global.CustomEvent = class {
  constructor(type, options) { this.type = type; Object.assign(this, options); }
};
let Card;
global.customElements = { define: (_name, value) => { Card = value; } };
require("../custom_components/phoneblock/frontend/phoneblock-calls-card.js");

function buttons(element) {
  return [
    ...(element.listeners.click ? [element] : []),
    ...element.children.flatMap(buttons),
  ];
}

async function main() {
  const card = new Card();
  card.setConfig({ entity: "sensor.calls", max_rows: 10 });
  const actions = [];
  card.hass = {
    language: "en",
    states: { "sensor.calls": { state: "7", attributes: {
      token_set: true, phonebook_available: false, config_entry_id: "entry",
      calls: [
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
      ],
    } } },
    callService: async (...args) => { actions.push(args); },
  };
  let visible = buttons(card);
  assert.deepEqual(visible.map((button) => button.textContent),
    ["Spam", "Not spam", "Spam", "Spam", "Not spam", "Not spam", "Not spam"]);
  await visible[0].listeners.click();
  assert.deepEqual(actions[0], ["phoneblock", "report_spam", {
    number: "+49123", config_entry_id: "entry",
  }]);
  assert.equal(card.event.type, "hass-notification");
  await visible[1].listeners.click();
  assert.equal(actions[1][1], "mark_not_spam");
  window.confirm = () => false;
  await visible[0].listeners.click();
  assert.equal(actions.length, 2);
  card._hass.states["sensor.calls"].attributes.phonebook_available = true;
  card.render();
  visible = buttons(card);
  assert.deepEqual(visible.map((button) => button.textContent),
    ["Spam", "Not spam", "Spam", "Spam", "Not spam", "Not spam", "Not spam"]);
  card._hass.states["sensor.calls"].attributes.token_set = false;
  card.render();
  assert.equal(buttons(card).length, 0);

  const pendingCard = new Card();
  pendingCard.setConfig({ entity: "sensor.calls" });
  const state = { state: "1", attributes: {
    token_set: true, config_entry_id: "entry",
    calls: [{ number: "+49123", assessment: "unknown" }],
  } };
  let resolve;
  let requests = 0;
  const hass = {
    language: "en", states: { "sensor.calls": state },
    callService: () => { requests++; return new Promise((done) => { resolve = done; }); },
  };
  window.confirm = () => true;
  pendingCard.hass = hass;
  const firstRender = pendingCard.children[0];
  const request = buttons(pendingCard)[0].listeners.click();
  pendingCard.hass = { ...hass, states: { ...hass.states, other: {} } };
  assert.equal(pendingCard.children[0], firstRender);
  pendingCard.hass = { ...hass, language: "de" };
  assert.notEqual(pendingCard.children[0], firstRender);
  assert.equal(pendingCard.children[0].children[1].textContent, "Anrufe");
  pendingCard.hass = { ...hass, states: { "sensor.calls": { ...state } } };
  assert.notEqual(pendingCard.children[0], firstRender);
  const secondRequest = buttons(pendingCard)[0].listeners.click();
  assert.equal(requests, 1);
  assert.equal(buttons(pendingCard)[0].disabled, true);
  await secondRequest;
  pendingCard.setConfig({ entity: "sensor.calls", title: "Calls" });
  assert.equal(buttons(pendingCard)[0].disabled, true);
  resolve();
  await request;
  assert.equal(buttons(pendingCard)[0].disabled, false);

  const german = new Card();
  german.setConfig({ entity: "sensor.calls" });
  german.hass = { language: "de", states: {}, callService: hass.callService };
  assert.equal(german.children[0].children[2].textContent, "Nicht verf\u00fcgbar");

  const times = new Card();
  times.setConfig({ entity: "sensor.calls" });
  times.hass = { language: "en", states: { "sensor.calls": {
    state: "9", attributes: { calls: [
      { epoch_s: 0, age_s: 125 },
      { age_s: 3600 },
      { epoch_s: 0, age_s: 0 },
      { epoch_s: 0, age_s: -1 },
      { epoch_s: 0 },
      { epoch_s: 0, age_s: null },
      { epoch_s: 0, age_s: "125" },
      { epoch_s: 0, age_s: Infinity },
      { epoch_s: Math.floor(Date.now() / 1000) - 120, age_s: 3600 },
    ] },
  } } };
  assert.deepEqual(times.children[0].children.slice(2).map(
    (row) => row.children[0].children[1].textContent
  ), ["2 min ago", "1 h ago", "0 min ago", "Time unknown", "Time unknown",
    "Time unknown", "Time unknown", "Time unknown", "2 min ago"]);
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
