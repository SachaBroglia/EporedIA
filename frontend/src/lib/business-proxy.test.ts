import assert from "node:assert/strict";
import { test } from "vitest";
import { demoEnabled, prepareBusiness, proxyCompanies } from "./business-proxy";
import { allowedModule, parseCompanies, parseContext } from "./business-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const next = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context };
const choices = [{ id, context, name: "Synthetic company", selected: true, permissions: ["assistant.generate"] }];

function request(headers: Record<string, string> = valid) {
  return new Request(origin + "/api/generate", { method: "POST", headers });
}
function protectedReply(status: number) {
  return new Response(null, { status, headers: { "X-Eporedia-Protected": "1" } });
}
function never(): never { assert.fail("Unexpected upstream access"); }

test("demo requires explicit opt-in and no protected settings", () => {
  assert.equal(demoEnabled({}), false);
  assert.equal(demoEnabled({ EPOREDIA_SYNTHETIC_DEMO: "1" }), true);
  assert.equal(demoEnabled({ ...env, EPOREDIA_SYNTHETIC_DEMO: "1" }), false);
  assert.equal(demoEnabled({ EPOREDIA_SYNTHETIC_DEMO: "1", EPOREDIA_OIDC_ISSUER: "" }), false);
});
test("missing configuration never falls back to prototype", async () => {
  const result = await prepareBusiness(request(), "/generate", {}, never);
  assert.ok(result instanceof Response && result.status === 503);
});
test("non-loopback service cannot receive a cookie", async () => {
  const result = await prepareBusiness(request(), "/generate", { ...env, EPOREDIA_BUSINESS_SERVICE_URL: "https://outside.invalid:443" }, never);
  assert.ok(result instanceof Response && result.status === 503);
});
test("unauthenticated and cross-origin requests stop before upload parsing", async () => {
  const cases: [Record<string, string>, number][] = [
    [{ Origin: origin, "X-Eporedia-Context": context }, 401],
    [{ ...valid, Cookie: cookie + "; " + cookie }, 401],
    [{ ...valid, Origin: "https://outside.invalid" }, 403],
    [{ ...valid, "Sec-Fetch-Site": "cross-site" }, 403],
    [{ ...valid, "X-Eporedia-Context": context + "," + context }, 403],
    [{ ...valid, "X-Eporedia-Company": id }, 403],
  ];
  for (const [headers, expected] of cases) {
    const result = await prepareBusiness(request(headers), "/rag/ask", env, never);
    assert.ok(result instanceof Response && result.status === expected);
  }
});
test("sends a bodyless permission check before forwarding validated body", async () => {
  const calls: string[] = [];
  const incoming = request({ ...valid, Cookie: cookie + "; other=private", Authorization: "Bearer forbidden" });
  const result = await prepareBusiness(incoming, "/generate", env, async (url, init) => {
    calls.push(String(url));
    const h = new Headers(init?.headers);
    assert.equal(h.get("Cookie"), cookie);
    assert.equal(h.get("Authorization"), null);
    assert.equal(h.get("Origin"), origin);
    assert.equal(h.get("X-Eporedia-Context"), context);
    assert.equal(init?.redirect, "error");
    if (calls.length === 1) {
      assert.equal(init?.body, undefined);
      assert.equal(h.get("X-Eporedia-Operation"), "/generate");
      return protectedReply(204);
    }
    assert.equal(h.get("X-Eporedia-Operation"), null);
    assert.equal(h.get("Content-Type"), "application/json");
    assert.equal(init?.body, '{"prompt":"synthetic"}');
    return protectedReply(200);
  });
  assert.ok(!(result instanceof Response));
  assert.equal((await result.send('{"prompt":"synthetic"}', 1000)).status, 200);
  assert.deepEqual(calls, ["http://127.0.0.1:8002/business/check", "http://127.0.0.1:8002/generate"]);
});
test("denied or unmarked check prevents sending confidential input", async () => {
  for (const [reply, expected] of [
    [protectedReply(403), 403],
    [protectedReply(429), 429],
    [new Response(null, { status: 204 }), 503],
  ] as const) {
    const result = await prepareBusiness(request(), "/generate", env, async () => reply);
    assert.ok(result instanceof Response && result.status === expected);
  }
});
test("rejects unmarked business result", async () => {
  let calls = 0;
  const result = await prepareBusiness(request(), "/generate", env, async () =>
    ++calls === 1 ? protectedReply(204) : Response.json({ answer: "unexpected" }));
  assert.ok(!(result instanceof Response));
  const result2 = await result.send("{}", 1000);
  assert.equal(result2.status, 503);
});
test("demo requests do not forward private credentials", async () => {
  const result = await prepareBusiness(request(), "/generate", { EPOREDIA_SYNTHETIC_DEMO: "1" }, async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8000/generate");
    assert.equal(new Headers(init?.headers).get("Cookie"), null);
    return new Response(null);
  });
  assert.ok(!(result instanceof Response));
  assert.equal((await result.send("{}", 1000)).status, 200);
});
test("company list is validated and extra upstream fields are discarded", async () => {
  const result = await proxyCompanies(request(), "companies", env, async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8002/business/companies");
    assert.equal(new Headers(init?.headers).get("X-Eporedia-Context"), null);
    return Response.json({ companies: [{ ...choices[0], internal: "hidden" }] },
      { headers: { "X-Eporedia-Protected": "1" } });
  });
  assert.deepEqual(await result.json(), { companies: choices });
});
test("selection sends the displayed old context and requested company", async () => {
  const result = await proxyCompanies(request({ ...valid, "X-Eporedia-Company": id }), "select", env, async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8002/business/select");
    const headers = new Headers(init?.headers);
    assert.equal(headers.get("X-Eporedia-Context"), context);
    assert.equal(headers.get("X-Eporedia-Company"), id);
    return Response.json({ context: next }, { headers: { "X-Eporedia-Protected": "1" } });
  });
  assert.deepEqual(await result.json(), { context: next });
});
test("company parsing rejects ambiguous membership snapshots", () => {
  assert.deepEqual(parseCompanies({ companies: [] }), []);
  assert.equal(parseCompanies({ companies: [{ ...choices[0], context: "invalid" }] }), null);
  assert.equal(parseCompanies({ companies: [...choices, ...choices] }), null);
  assert.equal(parseCompanies({ companies: [...choices, { ...choices[0], id: next }] }), null);
  assert.equal(parseCompanies({ companies: [...choices, { ...choices[0], id: next, selected: false, permissions: [], context: next }] }), null);
  assert.equal(parseContext({ context: [] }), null);
});
test("company proxy refuses unexpected routes and forged selection", async () => {
  assert.equal((await proxyCompanies(request(), "generate", env, never)).status, 404);
  assert.equal((await proxyCompanies(request(), "select", env, never)).status, 403);
});


test("permission snapshots reject invalid, duplicate or unselected grants", () => {
  for (const permissions of [undefined, null, ["INVALID"], [123], ["assistant.generate", "assistant.generate"]]) {
    assert.equal(parseCompanies({ companies: [{ ...choices[0], permissions }] }), null);
  }
  assert.equal(parseCompanies({ companies: [{ ...choices[0], selected: false }] }), null);
  assert.deepEqual(parseCompanies({ companies: [{ ...choices[0], selected: false, permissions: [] }] }),
    [{ ...choices[0], selected: false, permissions: [] }]);
});

test("module visibility requires the complete company-wide permission set", () => {
  assert.equal(allowedModule(["assistant.generate"], "assistant"), true);
  assert.equal(allowedModule(["documents.read"], "assistant"), false);
  assert.equal(allowedModule(["documents.read"], "documents"), false);
  assert.equal(allowedModule(["documents.read", "documents.upload"], "documents"), false);
  assert.equal(allowedModule(["documents.read", "documents.upload", "documents.ask"], "documents"), true);
});
