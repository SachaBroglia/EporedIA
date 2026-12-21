import assert from "node:assert/strict";
import { test } from "vitest";
import { allowedModule } from "./business-contract";
import { proxyArchiveDownload } from "./business-proxy";
import { originalDownloadName } from "./archive-download-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context,
  "X-Eporedia-Document": id, "X-Eporedia-Version": version };
const file = new Uint8Array([37, 80, 68, 70]);
const filename = "document-" + version + ".pdf";
const responseHeaders = { "X-Eporedia-Protected": "1", "X-Eporedia-Company": company,
  "X-Eporedia-Document": id, "X-Eporedia-Version": version,
  "Content-Type": "application/octet-stream", "Content-Length": "4",
  "Content-Disposition": 'attachment; filename="' + filename + '"' };
function input(headers: Record<string, string> = valid, body?: BodyInit) {
  return new Request(origin + "/api/archive/download", { method: "POST", headers, body });
}
function attachment(headers: Record<string, string> = {}, body: BodyInit = file) {
  return new Response(body, { headers: { ...responseHeaders, ...headers } });
}
function never(): never { assert.fail("Unexpected upstream access"); }

test("downloads only the exact protected original with projected safe headers", async () => {
  const response = await proxyArchiveDownload(input({ ...valid, Cookie: cookie + "; ignored=secret", Authorization: "Bearer forbidden" }), env, async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8002/archive/download");
    const headers = new Headers(init?.headers);
    assert.equal(headers.get("cookie"), cookie);
    assert.equal(headers.get("authorization"), null);
    assert.equal(headers.get("X-Eporedia-Context"), context);
    assert.equal(headers.get("X-Eporedia-Document"), id);
    assert.equal(headers.get("X-Eporedia-Version"), version);
    assert.equal(init?.body, undefined);
    assert.equal(init?.redirect, "error");
    return attachment({ "X-Internal-Path": "private" });
  });
  assert.equal(response.status, 200);
  assert.deepEqual(new Uint8Array(await response.arrayBuffer()), file);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("content-disposition"), responseHeaders["Content-Disposition"]);
  assert.equal(response.headers.get("x-content-type-options"), "nosniff");
  assert.equal(response.headers.get("x-internal-path"), null);
});
test("rejects an invalid session, context, company override, identifier, partial or body request", async () => {
  for (const [headers, expected] of [
    [{ ...valid, Cookie: "" }, 401], [{ ...valid, Origin: "https://foreign.invalid" }, 403],
    [{ ...valid, "X-Eporedia-Context": "" }, 403], [{ ...valid, "X-Eporedia-Company": company }, 403],
    [{ ...valid, "X-Eporedia-Document": "../private" }, 400],
    [{ ...valid, "X-Eporedia-Version": version.toUpperCase() }, 400],
    [{ ...valid, Range: "bytes=0-1" }, 400],
  ] as const) assert.equal((await proxyArchiveDownload(input(headers), env, never)).status, expected);
  assert.equal((await proxyArchiveDownload(input(valid, "unexpected"), env, never)).status, 400);
});
test("accepts an empty POST represented as a readable stream", async () => {
  const response = await proxyArchiveDownload(input({ ...valid, "Content-Length": "0" }, new Uint8Array(0)), env,
    async () => attachment());
  assert.equal(response.status, 200);
});
test("never uses the prototype demo or an external backend", async () => {
  assert.equal((await proxyArchiveDownload(input(), { EPOREDIA_SYNTHETIC_DEMO: "1" }, never)).status, 503);
  assert.equal((await proxyArchiveDownload(input(), { ...env, EPOREDIA_BUSINESS_SERVICE_URL: "https://foreign.invalid" }, never)).status, 503);
});
test("preserves protected access refusal without leaking backend details", async () => {
  for (const status of [401, 403, 429]) {
    const response = await proxyArchiveDownload(input(), env, async () =>
      new Response("private filename", { status, headers: { "X-Eporedia-Protected": "1" } }));
    assert.equal(response.status, status);
    assert.equal((await response.text()).includes("private filename"), false);
  }
});
test("refuses unmarked, partial, mismatched and unsafe attachment headers", async () => {
  for (const reply of [
    new Response(file),
    new Response(file, { status: 206, headers: responseHeaders }),
    attachment({ "X-Eporedia-Version": id }),
    attachment({ "X-Eporedia-Company": "invalid" }),
    attachment({ "Content-Type": "text/html" }),
    attachment({ "Content-Disposition": "inline" }),
    attachment({ "Content-Range": "bytes 0-3/4" }),
    attachment({ "Content-Encoding": "gzip" }),
    attachment({ "Set-Cookie": "bad=1" }),
    attachment({ "Location": "https://foreign.invalid" }),
  ]) assert.equal((await proxyArchiveDownload(input(), env, async () => reply)).status, 503);
});
test("rejects oversized, truncated and overlong files before returning bytes", async () => {
  for (const reply of [
    attachment({ "Content-Length": String(10 * 1024 * 1024 + 1) }),
    attachment({ "Content-Length": "5" }),
    attachment({ "Content-Length": "3" }),
  ]) {
    const response = await proxyArchiveDownload(input(), env, async () => reply);
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), { error: "ARCHIVE_UNAVAILABLE" });
  }
});
test("preserves a safe original filename, never a path or disguised extension", () => {
  assert.equal(originalDownloadName("Fattura è 2026.pdf", filename), "Fattura è 2026.pdf");
  for (const name of ["../private.pdf", "invoice.exe", "CON.pdf", "bad\u202e.pdf", "bad\n.pdf"])
    assert.equal(originalDownloadName(name, filename), filename);
});

test("catalog permission alone does not grant original download", () => {
  assert.equal(allowedModule(["archive.read"], "archiveDownload"), false);
  assert.equal(allowedModule(["archive.download"], "archiveDownload"), false);
  assert.equal(allowedModule(["archive.read", "archive.upload"], "archiveDownload"), false);
  assert.equal(allowedModule(["archive.read", "archive.download"], "archiveDownload"), true);
});
