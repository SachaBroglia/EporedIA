import assert from "node:assert/strict";
import { test } from "vitest";
import { proxyArchiveList } from "./business-proxy";
import { CATALOG_MAX_BODY, CATALOG_MAX_RESPONSE, parseCatalogPage } from "./archive-catalog-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const site = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee";
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context, "Content-Type": "application/json" };
const row = { document_id: id, title: "Synthetic invoice", category: "invoice",
  document_date: "2026-01-05", site_id: site, version_id: version,
  version_number: 1, original_filename: "synthetic.pdf",
  content_type: "application/pdf", byte_size: 100 };
const page = { company_id: company, documents: [row], next_cursor: { date: row.document_date, id } };
const body = '{"search":"synthetic","limit":25}';

function input(headers: Record<string, string> = valid, content: BodyInit = body) {
  return new Request(origin + "/api/archive/list", { method: "POST", headers, body: content });
}
function protectedReply(status: number) {
  return new Response(null, { status, headers: { "X-Eporedia-Protected": "1" } });
}
function result(value: unknown = page) {
  return Response.json(value, { headers: { "X-Eporedia-Protected": "1" } });
}
function never(): never { assert.fail("Unexpected upstream access"); }

test("catalog performs a distinct read-only preflight with the exact context and site", async () => {
  const calls: string[] = [];
  const incoming = input({ ...valid, Cookie: cookie + "; unrelated=private",
    Authorization: "Bearer forbidden", "X-Eporedia-Site": site });
  const response = await proxyArchiveList(incoming, env, async (url, init) => {
    calls.push(String(url));
    const h = new Headers(init?.headers);
    assert.equal(h.get("Cookie"), cookie);
    assert.equal(h.get("Authorization"), null);
    assert.equal(h.get("X-Eporedia-Context"), context);
    assert.equal(h.get("X-Eporedia-Site"), site);
    assert.equal(h.get("X-Eporedia-Request"), null);
    if (calls.length === 1) {
      assert.equal(init?.body, undefined);
      assert.equal(incoming.bodyUsed, false);
      return protectedReply(204);
    }
    assert.equal(new TextDecoder().decode(init?.body as ArrayBuffer), body);
    assert.equal(init?.redirect, "error");
    return result();
  });
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), page);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(calls, ["http://127.0.0.1:8002/archive/read-check", "http://127.0.0.1:8002/archive/list"]);
});
test("rejects forged scope, invalid session and cross-origin before consuming search", async () => {
  for (const [headers, expected] of [
    [{ ...valid, Cookie: "" }, 401],
    [{ ...valid, Origin: "https://other.invalid" }, 403],
    [{ ...valid, "X-Eporedia-Context": "invalid" }, 403],
    [{ ...valid, "X-Eporedia-Company": company }, 403],
    [{ ...valid, "X-Eporedia-Site": "invalid" }, 400],
    [{ ...valid, "X-Eporedia-Request": id }, 400],
  ] as const) {
    const incoming = input(headers);
    assert.equal((await proxyArchiveList(incoming, env, never)).status, expected);
    assert.equal(incoming.bodyUsed, false);
  }
});
test("catalog cannot fall back to demo or send a cookie to an external URL", async () => {
  assert.equal((await proxyArchiveList(input(), { EPOREDIA_SYNTHETIC_DEMO: "1" }, never)).status, 503);
  assert.equal((await proxyArchiveList(input(), { ...env, EPOREDIA_BUSINESS_SERVICE_URL: "https://external.invalid:443" }, never)).status, 503);
});
test("unmarked, denied and disabled preflights never consume search input", async () => {
  for (const [reply, expected] of [
    [protectedReply(401), 401], [protectedReply(403), 403],
    [protectedReply(404), 503], [new Response(null, { status: 204 }), 503],
  ] as const) {
    const incoming = input();
    assert.equal((await proxyArchiveList(incoming, env, async () => reply)).status, expected);
    assert.equal(incoming.bodyUsed, false);
  }
});
test("catalog request cap applies with and without Content-Length", async () => {
  for (const incoming of [
    input({ ...valid, "Content-Length": String(CATALOG_MAX_BODY + 1) }),
    input(valid, new Uint8Array(CATALOG_MAX_BODY + 1)),
  ]) {
    let calls = 0;
    const response = await proxyArchiveList(incoming, env, async () => {
      assert.equal(++calls, 1); return protectedReply(204);
    });
    assert.equal(response.status, 413);
  }
});
test("validates the bounded upstream page and does not expose unexpected metadata", async () => {
  for (const reply of [
    result({ ...page, internal_path: "private" }),
    result({ ...page, documents: [{ ...row, sha256_digest: "private" }] }),
    result({ ...page, documents: Array.from({ length: 51 }, () => row) }),
    result({ ...page, next_cursor: { date: null, id } }),
    Response.json(page),
    Response.json(page, { headers: { "X-Eporedia-Protected": "1", "Set-Cookie": "bad=1" } }),
    new Response(" ".repeat(CATALOG_MAX_RESPONSE + 1), { headers: { "X-Eporedia-Protected": "1" } }),
  ]) {
    let calls = 0;
    const response = await proxyArchiveList(input(), env, async () =>
      ++calls === 1 ? protectedReply(204) : reply);
    assert.equal(response.status, 503);
    assert.equal(response.headers.get("set-cookie"), null);
    assert.deepEqual(await response.json(), { error: "ARCHIVE_UNAVAILABLE" });
  }
});
test("site-scoped response must not contain a different site", async () => {
  let calls = 0;
  const response = await proxyArchiveList(input({ ...valid, "X-Eporedia-Site": id }), env, async () =>
    ++calls === 1 ? protectedReply(204) : result());
  assert.equal(response.status, 503);
});
test("maps protected errors without returning upstream search details", async () => {
  let calls = 0;
  const response = await proxyArchiveList(input(), env, async () => ++calls === 1
    ? protectedReply(204) : new Response("Private filename", {
      status: 400, headers: { "X-Eporedia-Protected": "1" },
    }));
  assert.equal(response.status, 400);
  assert.deepEqual(await response.json(), { error: "INVALID_REQUEST" });
});
test("catalog parser accepts null dates, Unicode metadata and an empty page", () => {
  assert.deepEqual(parseCatalogPage(page), page);
  const undated = { ...row, title: "Fattura è 🧾", document_date: null };
  assert.deepEqual(parseCatalogPage({ ...page, documents: [undated], next_cursor: null }),
    { ...page, documents: [undated], next_cursor: null });
  const empty = { ...page, documents: [], next_cursor: null };
  assert.deepEqual(parseCatalogPage(empty), empty);
});
test("catalog parser rejects duplicate rows, invalid dates, fields and unsafe numeric values", () => {
  for (const invalidRow of [
    { ...row, document_date: "2026-02-31" },
    { ...row, original_filename: "../bad.pdf" },
    { ...row, byte_size: Number.MAX_SAFE_INTEGER + 1 },
    { ...row, title: "bad\nname" },
    { ...row, version_number: 0 },
    { ...row, category: "bad category" },
  ]) assert.equal(parseCatalogPage({ ...page, documents: [invalidRow], next_cursor: null }), null);
  assert.equal(parseCatalogPage({ ...page, documents: [row, row], next_cursor: null }), null);
  assert.equal(parseCatalogPage({ ...page, documents: [], next_cursor: page.next_cursor }), null);
});
