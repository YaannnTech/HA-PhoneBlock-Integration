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
      ],
    } } },
    callService: async (...args) => { actions.push(args); },
  };
  let visible = buttons(card);
  assert.deepEqual(visible.map((button) => button.textContent),
    ["Spam", "Not spam", "Spam", "Spam"]);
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
  assert.deepEqual(visible.map((button) => button.textContent), ["Spam", "Spam", "Spam"]);
  card._hass.states["sensor.calls"].attributes.token_set = false;
  card.render();
  assert.equal(buttons(card).length, 0);
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
