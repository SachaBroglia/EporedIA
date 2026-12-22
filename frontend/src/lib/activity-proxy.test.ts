import assert from "node:assert/strict";
import { test } from "vitest";
import { proxyActivity } from "./business-proxy";
import { parseActivity } from "./activity-contract";
import { allowedModule } from "./business-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context };
const event = { id, user_id: id, company_id: company, site_id: null, resource_id: company,
  occurred_at: "2026-12-22T11:10:54.123456+00:00", action: "audit.read", outcome: "success" };
const page = { context, events: [event] };
const marked = { "X-Eporedia-Protected": "1" };
function request(extra: Record<string, string> = {}, body?: string) {
  return new Request(origin + "/api/audit/recent", { method: "POST", headers: { ...valid, ...extra }, body });
}
function never(): never { assert.fail("Unexpected upstream access"); }

test("review requires its own company grant", () => {
  assert.ok(allowedModule(["audit.read"], "activity"));
  assert.ok(!allowedModule(["audit.export", "archive.read"], "activity"));
});
test("forwards the single session and current context without unrelated input", async () => {
  const result = await proxyActivity(request({ Cookie: cookie + "; unrelated=private", "X-User-Id": id }), env,
    async (url, init) => {
      assert.equal(String(url), env.EPOREDIA_BUSINESS_SERVICE_URL + "/audit/recent");
      assert.equal(init?.method, "POST");
      assert.equal(init?.redirect, "error");
      assert.equal(init?.cache, "no-store");
      assert.equal(init?.body, undefined);
      const headers = new Headers(init?.headers);
      assert.equal(headers.get("cookie"), cookie);
      assert.equal(headers.get("x-eporedia-context"), context);
      assert.equal(headers.get("x-user-id"), null);
      return Response.json(page, { headers: marked });
    });
  assert.equal(result.status, 200);
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.deepEqual(await result.json(), page);
});
test("rejects cross-origin, ambiguous cookies, stale header formats and target overrides", async () => {
  const cases: Record<string, string>[] = [
    { Origin: "https://other.invalid" }, { Cookie: cookie + "; " + cookie }, { Cookie: "" },
    { "X-Eporedia-Company": id }, { "X-Eporedia-Site": id }, { "X-Eporedia-Context": "bad" },
  ];
  for (const extra of cases) assert.ok([401, 403].includes((await proxyActivity(request(extra), env, never)).status));
  assert.equal((await proxyActivity(request({}, "{}"), env, never)).status, 403);
});
test("never uses a demo or external backend", async () => {
  assert.equal((await proxyActivity(request(), { EPOREDIA_SYNTHETIC_DEMO: "1" }, never)).status, 503);
  assert.equal((await proxyActivity(request(), { ...env, EPOREDIA_BUSINESS_SERVICE_URL: origin }, never)).status, 503);
});
test("protects the boundary against redirects and unexpected headers", async () => {
  const variants: Record<string, string>[] = [{}, { ...marked, "set-cookie": "other=private" },
    { ...marked, location: origin }, { ...marked, "content-type": "text/plain" }];
  for (const headers of variants) {
    const result = await proxyActivity(request(), env, async () => Response.json(page, { headers }));
    assert.equal(result.status, 503);
    assert.ok(!(await result.text()).includes(id));
  }
});
test("sanitizes service errors while retaining the denial status", async () => {
  for (const status of [401, 403, 429, 504]) {
    const result = await proxyActivity(request(), env,
      async () => new Response("private", { headers: marked, status }));
    assert.equal(result.status, status);
    assert.ok(!(await result.text()).includes("private"));
  }
});
test("rejects oversized or mismatched reports as a unit", async () => {
  for (const data of [{ ...page, context: id }, { ...page, events: [event, event] }, "x".repeat(33000)]) {
    const result = await proxyActivity(request(), env, async () => Response.json(data, { headers: marked }));
    assert.equal(result.status, 503);
  }
});
test("accepts PostgreSQL timestamps and an empty log", () => {
  assert.deepEqual(parseActivity(page, context, company), [event]);
  assert.deepEqual(parseActivity({ context, events: [] }, context, company), []);
});
test("rejects foreign, mixed, duplicate and excessive events", () => {
  assert.equal(parseActivity(page, context, id), null);
  const foreign = { ...event, id: company, company_id: id, resource_id: id };
  for (const events of [[event, foreign], [event, event], Array(51).fill(event)]) {
    assert.equal(parseActivity({ context, events }, context), null);
  }
});
test("rejects sensitive fields, unknown actions and malformed metadata", () => {
  for (const invalid of [{ text: "hidden" }, { action: "login.started" }, { action: "constructor" },
    { occurred_at: "yesterday" }, { user_id: "name" }, { site_id: id }, { outcome: "failed" },
    { resource_id: id }, { action: "archive.ready", outcome: "denied" }]) {
    assert.equal(parseActivity({ context, events: [{ ...event, ...invalid }] }, context), null);
  }
});
