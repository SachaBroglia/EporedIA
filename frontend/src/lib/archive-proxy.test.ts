import assert from "node:assert/strict";
import { test } from "vitest";
import { proxyArchiveUpload } from "./business-proxy";
import { ARCHIVE_MAX_ENVELOPE, allowedModule, parseArchiveReceipt } from "./business-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const requestId = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const company = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const document = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee";
const site = "ffffffff-ffff-ffff-ffff-ffffffffffff";
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context,
  "X-Eporedia-Request": requestId, "Content-Type": "application/json" };
const receipt = { company_id: company, document_id: document, version_id: version,
  request_id: requestId, byte_size: 100, state: "ready" };
const payload = '{"title":"Synthetic"}';

function input(headers: Record<string, string> = valid, body: BodyInit = payload) {
  return new Request(origin + "/api/archive/upload", { method: "POST", headers, body });
}
function protectedReply(status: number) {
  return new Response(null, { status, headers: { "X-Eporedia-Protected": "1" } });
}
function saved(data: unknown = receipt) {
  return Response.json(data, { headers: { "X-Eporedia-Protected": "1" } });
}
function never(): never { assert.fail("Unexpected upstream access"); }

test("archive grants are independent from temporary analysis", () => {
  assert.equal(allowedModule(["archive.read"], "archive"), true);
  assert.equal(allowedModule(["archive.read"], "archiveUpload"), false);
  assert.equal(allowedModule(["documents.read", "documents.upload"], "archive"), false);
  assert.equal(allowedModule(["archive.read", "archive.upload"], "archive"), true);
  assert.equal(allowedModule(["archive.read", "archive.upload"], "archiveUpload"), true);
});
test("archive never falls back to synthetic demo or external service", async () => {
  assert.equal((await proxyArchiveUpload(input(), { EPOREDIA_SYNTHETIC_DEMO: "1" }, never)).status, 503);
  assert.equal((await proxyArchiveUpload(input(),
    { ...env, EPOREDIA_BUSINESS_SERVICE_URL: "https://external.invalid:443" }, never)).status, 503);
});
test("refuses invalid origin, cookie, context, company or request key without reading input", async () => {
  const cases: [Record<string, string>, number][] = [
    [{ ...valid, Cookie: "" }, 401],
    [{ ...valid, Origin: "https://external.invalid" }, 403],
    [{ ...valid, "X-Eporedia-Context": "invalid" }, 403],
    [{ ...valid, "X-Eporedia-Company": company }, 403],
    [{ ...valid, "X-Eporedia-Request": "invalid" }, 400],
    [{ ...valid, "X-Eporedia-Site": "invalid" }, 400],
  ];
  for (const [headers, status] of cases) {
    const incoming = input(headers);
    assert.equal((await proxyArchiveUpload(incoming, env, never)).status, status);
    assert.equal(incoming.bodyUsed, false);
  }
});
test("preflight and upload use the same context and scoped credentials", async () => {
  const calls: string[] = [];
  const incoming = input({ ...valid, "X-Eporedia-Site": site,
    Authorization: "Bearer forbidden", Cookie: cookie + "; unrelated=private" });
  const result = await proxyArchiveUpload(incoming, env, async (url, init) => {
    calls.push(String(url));
    const h = new Headers(init?.headers);
    assert.equal(h.get("Cookie"), cookie);
    assert.equal(h.get("Authorization"), null);
    assert.equal(h.get("Origin"), origin);
    assert.equal(h.get("X-Eporedia-Context"), context);
    assert.equal(h.get("X-Eporedia-Site"), site);
    assert.equal(init?.redirect, "error");
    if (calls.length === 1) {
      assert.equal(init?.body, undefined);
      assert.equal(incoming.bodyUsed, false);
      assert.equal(h.get("X-Eporedia-Request"), null);
      return protectedReply(204);
    }
    assert.equal(h.get("X-Eporedia-Request"), requestId);
    assert.equal(h.get("Content-Type"), "application/json");
    assert.equal(new TextDecoder().decode(init?.body as ArrayBuffer), payload);
    return saved();
  });
  assert.equal(result.status, 200);
  assert.deepEqual(await result.json(), receipt);
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.deepEqual(calls, ["http://127.0.0.1:8002/archive/check", "http://127.0.0.1:8002/archive/upload"]);
});
test("denied, disabled or unprotected preflight never reads envelope", async () => {
  for (const [reply, expected] of [
    [protectedReply(403), 403], [protectedReply(401), 401],
    [protectedReply(404), 503], [new Response(null, { status: 204 }), 503],
  ] as const) {
    const incoming = input();
    assert.equal((await proxyArchiveUpload(incoming, env, async () => reply)).status, expected);
    assert.equal(incoming.bodyUsed, false);
  }
});
test("blocks unsupported encoding and oversized or conflicting lengths after preflight", async () => {
  for (const [headers, status] of [
    [{ ...valid, "Content-Encoding": "gzip" }, 415],
    [{ ...valid, "Content-Type": "multipart/form-data" }, 415],
    [{ ...valid, "Content-Length": String(ARCHIVE_MAX_ENVELOPE + 1) }, 413],
    [{ ...valid, "Content-Length": "abc" }, 400],
    [{ ...valid, "Content-Length": "1" }, 400],
    [{ ...valid, "Content-Length": "1000" }, 400],
  ] as const) {
    let calls = 0;
    const result = await proxyArchiveUpload(input(headers), env, async () => {
      assert.equal(++calls, 1);
      return protectedReply(204);
    });
    assert.equal(result.status, status);
  }
});
test("counts actual body bytes when Content-Length is absent", async () => {
  let calls = 0;
  const response = await proxyArchiveUpload(input(valid, new Uint8Array(ARCHIVE_MAX_ENVELOPE + 1)), env,
    async () => { assert.equal(++calls, 1); return protectedReply(204); });
  assert.equal(response.status, 413);
});
test("maps protected errors without exposing upstream details", async () => {
  let calls = 0;
  const response = await proxyArchiveUpload(input(), env, async () => ++calls === 1
    ? protectedReply(204)
    : new Response("private database details", {
        status: 422, headers: { "X-Eporedia-Protected": "1" },
      }));
  assert.equal(response.status, 422);
  assert.deepEqual(await response.json(), { error: "INVALID_DOCUMENT" });
});
test("rejects forged, incomplete or unmarked receipts", async () => {
  for (const reply of [
    saved({ ...receipt, request_id: document }),
    saved({ ...receipt, storage_path: "private" }),
    saved({ ...receipt, state: "pending" }),
    Response.json(receipt),
    Response.json(receipt, { headers: { "X-Eporedia-Protected": "1", "Set-Cookie": "bad=1" } }),
  ]) {
    let calls = 0;
    const response = await proxyArchiveUpload(input(), env, async () =>
      ++calls === 1 ? protectedReply(204) : reply);
    assert.equal(response.status, 503);
    assert.equal(response.headers.get("set-cookie"), null);
  }
});
test("receipt parser validates size, exact identifiers and ready state", () => {
  assert.deepEqual(parseArchiveReceipt(receipt, requestId), receipt);
  for (const data of [null, [], { ...receipt, byte_size: 0 },
    { ...receipt, byte_size: 1.5 }, { ...receipt, byte_size: 11 * 1024 * 1024 },
    { ...receipt, company_id: "bad" }]) assert.equal(parseArchiveReceipt(data, requestId), null);
});
test("limits concurrent archive requests and releases admission after a failure", async () => {
  let finish!: (response: Response) => void;
  const waiting = new Promise<Response>((resolve) => { finish = resolve; });
  const first = proxyArchiveUpload(input(), env, async () => waiting);
  const second = proxyArchiveUpload(input(), env, async () => waiting.then(() => protectedReply(403)));
  assert.equal((await proxyArchiveUpload(input(), env, never)).status, 429);
  finish(protectedReply(403));
  assert.equal((await first).status, 403);
  assert.equal((await second).status, 403);
  assert.equal((await proxyArchiveUpload(input(), env, async () => protectedReply(403))).status, 403);
});
