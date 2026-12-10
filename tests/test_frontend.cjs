"use strict";

// Behavior tests for the frontend form script (frontend/app.js). Runs the
// real script inside node:vm against minimal stub document/fetch objects:
// this verifies handler behavior (request shape, token handling, rendering,
// error feedback), not browser end-to-end integration.

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const APP_JS = path.join(__dirname, "..", "frontend", "app.js");
const ORIGIN = "https://frontend.test";
const VALID_CODE = "AbCdEf123456";

// Minimal element stand-in: textContent assignment removes child nodes, as in
// the DOM, so assertions on the result area see exactly what the script built.
class StubElement {
  constructor(id) {
    this.id = id;
    this.children = [];
    this.handlers = {};
    this.value = "";
    this._text = "";
  }
  get textContent() {
    return this._text;
  }
  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }
  appendChild(child) {
    this.children.push(child);
  }
  addEventListener(type, handler) {
    this.handlers[type] = handler;
  }
}

// Loads app.js in a fresh context and returns the stub elements plus a log of
// every fetch call. fetchImpl backs the stub fetch.
function loadApp(fetchImpl) {
  const ids = ["create-form", "url", "token", "status", "result"];
  const elements = {};
  for (const id of ids) elements[id] = new StubElement(id);
  const document = {
    getElementById: (id) => elements[id] || null,
    createElement: (tag) => {
      const el = new StubElement(tag);
      el.tag = tag;
      return el;
    },
  };
  const calls = [];
  const context = vm.createContext({
    document,
    location: { origin: ORIGIN },
    AbortSignal,
    fetch: (...args) => {
      calls.push(args);
      return fetchImpl(...args);
    },
  });
  vm.runInContext(fs.readFileSync(APP_JS, "utf8"), context);
  return { elements, calls };
}

// Fires the form's submit handler with a stub event and resolves once the
// handler's promise settles.
async function submit(app) {
  const event = {
    defaultPrevented: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
  };
  await app.elements["create-form"].handlers.submit(event);
  return event;
}

function fetchResponding(status, ok, payload) {
  return () =>
    Promise.resolve({ ok, status, json: () => Promise.resolve(payload) });
}

test("submit posts the URL to /api as JSON with the bearer token and clears the token field", async () => {
  const app = loadApp(fetchResponding(201, true, { code: VALID_CODE }));
  app.elements.url.value = "https://example.com/dest";
  app.elements.token.value = "secret-token";

  const event = await submit(app);

  assert.equal(event.defaultPrevented, true, "form navigation was not prevented");
  assert.equal(app.calls.length, 1, "expected exactly one fetch call");
  const [url, options] = app.calls[0];
  assert.equal(url, "/api");
  assert.equal(options.method, "POST");
  assert.equal(options.headers["Content-Type"], "application/json");
  assert.equal(options.headers["Authorization"], "Bearer secret-token");
  assert.deepEqual(JSON.parse(options.body), { url: "https://example.com/dest" });
  assert.equal(app.elements.token.value, "", "token field was not cleared");
});

test("submit omits the Authorization header when no token was entered", async () => {
  const app = loadApp(fetchResponding(201, true, { code: VALID_CODE }));
  app.elements.url.value = "https://example.com/dest";

  await submit(app);

  const [, options] = app.calls[0];
  assert.equal("Authorization" in options.headers, false,
    "Authorization header sent without a token");
});

test("valid response renders the short link as a same-origin clickable anchor", async () => {
  const app = loadApp(fetchResponding(201, true, { code: VALID_CODE }));
  app.elements.url.value = "https://example.com/dest";

  await submit(app);

  const result = app.elements.result;
  assert.equal(result.children.length, 1, "expected exactly one rendered child");
  const link = result.children[0];
  assert.equal(link.tag, "a", "rendered element is not an anchor");
  const expected = ORIGIN + "/api/" + VALID_CODE;
  assert.equal(link.href, expected);
  assert.ok(link.href.startsWith(ORIGIN + "/"), "link is not same-origin");
  assert.equal(link.textContent, expected, "link text does not show the target");
  assert.notEqual(app.elements.status.textContent, "", "no success feedback");
});

test("invalid codes are rejected without rendering any link", async () => {
  const invalidCodes = ["short", "x".repeat(13), "has space1234", "abc!ef123456", 42, null];
  for (const code of invalidCodes) {
    const app = loadApp(fetchResponding(201, true, { code }));
    app.elements.url.value = "https://example.com/dest";

    await submit(app);

    assert.equal(app.elements.result.children.length, 0,
      `link rendered for invalid code ${JSON.stringify(code)}`);
    assert.match(app.elements.status.textContent, /unexpected/i,
      `no error feedback for invalid code ${JSON.stringify(code)}`);
  }
});

test("failed request surfaces the server's error detail without a link", async () => {
  const app = loadApp(fetchResponding(401, false, { error: "creation token required" }));
  app.elements.url.value = "https://example.com/dest";

  await submit(app);

  assert.equal(app.elements.result.children.length, 0, "link rendered on error");
  const status = app.elements.status.textContent;
  assert.match(status, /401/, "status does not mention the HTTP status");
  assert.match(status, /creation token required/, "status omits the server error detail");
});

test("network failure shows useful feedback and still clears the token field", async () => {
  const app = loadApp(() => Promise.reject(new Error("offline")));
  app.elements.url.value = "https://example.com/dest";
  app.elements.token.value = "secret-token";

  await submit(app);

  assert.equal(app.elements.token.value, "", "token field was not cleared");
  assert.equal(app.elements.result.children.length, 0, "link rendered on network failure");
  assert.match(app.elements.status.textContent, /network error/i,
    "status does not report a network error");
});

test("unparseable success body is reported as an unexpected response", async () => {
  const app = loadApp(() =>
    Promise.resolve({ ok: true, status: 201, json: () => Promise.reject(new Error("no json")) }));
  app.elements.url.value = "https://example.com/dest";

  await submit(app);

  assert.equal(app.elements.result.children.length, 0, "link rendered on unparseable body");
  assert.match(app.elements.status.textContent, /unexpected/i,
    "status does not report an unexpected response");
});