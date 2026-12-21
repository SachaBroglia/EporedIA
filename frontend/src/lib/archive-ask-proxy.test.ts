import assert from "node:assert/strict";
import { test } from "vitest";
import { proxyArchiveAsk } from "./business-proxy";
import { allowedModule } from "./business-contract";
import { parseAnswer, parseQuestion, type AskInput } from "./archive-ask-contract";

const origin = "https://app.example.invalid";
const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const cookie = "__Host-eporedia-session=" + "a".repeat(43);
const env = { EPOREDIA_AUTH_PUBLIC_ORIGIN: origin, EPOREDIA_BUSINESS_SERVICE_URL: "http://127.0.0.1:8002" };
const valid = { Origin: origin, Cookie: cookie, "X-Eporedia-Context": context, "Content-Type": "application/json" };
const pair = { document_id: id, version_id: version };
const input: AskInput = { question: "Due date?", language: "en", documents: [pair] };
const citation = { ...pair, source_id: "S1", page_number: 1, text: "Synthetic evidence" };
const reply = { company_id: company, language: "en", answer: "Synthetic answer",
  insufficient_information: false, documents: [pair], citations: [citation] };
const marked = { "X-Eporedia-Protected": "1" };
function request(headers: Record<string, string> = valid, body = JSON.stringify(input)) {
  return new Request(origin + "/api/archive/ask", { method: "POST", headers, body });
}
function never(): never { assert.fail("Unexpected upstream access"); }
function check() { return new Response(null, { status: 204, headers: marked }); }

test("only sends the selected versions and question after a protected read check", async () => {
  const calls: string[] = [];
  const incoming = request({ ...valid, Cookie: cookie + "; ignored=secret", Authorization: "private" });
  const result = await proxyArchiveAsk(incoming, env, async (url, init) => {
    calls.push(String(url));
    const headers = new Headers(init?.headers);
    assert.equal(headers.get("cookie"), cookie);
    assert.equal(headers.get("authorization"), null);
    assert.equal(headers.get("X-Eporedia-Context"), context);
    assert.equal(init?.redirect, "error");
    if (calls.length === 1) {
      assert.equal(incoming.bodyUsed, false);
      assert.equal(init?.body, undefined);
      return check();
    }
    assert.deepEqual(JSON.parse(new TextDecoder().decode(init?.body as ArrayBuffer)), input);
    return Response.json(reply, { headers: marked });
  });
  assert.deepEqual(calls, ["http://127.0.0.1:8002/archive/read-check", "http://127.0.0.1:8002/archive/ask"]);
  assert.equal(result.headers.get("cache-control"), "no-store");
  assert.deepEqual(await result.json(), reply);
});

test("rejects cross-origin calls, missing credentials and company overrides", async () => {
  for (const [headers, expected] of [
    [{ ...valid, Cookie: "" }, 401], [{ ...valid, Origin: "https://foreign.invalid" }, 403],
    [{ ...valid, "X-Eporedia-Context": "" }, 403], [{ ...valid, "X-Eporedia-Company": id }, 403],
    [{ ...valid, "X-Eporedia-Site": "invalid" }, 400],
  ] as const) assert.equal((await proxyArchiveAsk(request(headers), env, never)).status, expected);
});

test("does not fall back to a demo or an external backend", async () => {
  assert.equal((await proxyArchiveAsk(request(), { EPOREDIA_SYNTHETIC_DEMO: "1" }, never)).status, 503);
  assert.equal((await proxyArchiveAsk(request(), { ...env, EPOREDIA_BUSINESS_SERVICE_URL: "https://foreign.invalid" }, never)).status, 503);
});

test("a denied preflight does not consume the question", async () => {
  const incoming = request();
  const response = await proxyArchiveAsk(incoming, env, async () =>
    new Response("private", { status: 403, headers: marked }));
  assert.equal(response.status, 403);
  assert.equal(incoming.bodyUsed, false);
  assert.equal((await response.text()).includes("private"), false);
});

test("rejects malformed or oversized questions before processing", async () => {
  for (const [body, code] of [["{", 400], ["x".repeat(16385), 413],
    [JSON.stringify({ ...input, question: " " }), 400]] as const) {
    let calls = 0;
    const result = await proxyArchiveAsk(request(valid, body), env, async () => { calls++; return check(); });
    assert.equal(result.status, code);
    assert.equal(calls, 1);
  }
});

test("rejects mismatched, partial and unmarked upstream responses", async () => {
  for (const response of [
    Response.json(reply),
    Response.json({ ...reply, internal_path: "private" }, { headers: marked }),
    Response.json({ ...reply, documents: [] }, { headers: marked }),
    Response.json(reply, { headers: { ...marked, "Set-Cookie": "bad=1" } }),
    new Response("x".repeat(262145), { headers: marked }),
  ]) {
    let calls = 0;
    const result = await proxyArchiveAsk(request(), env, async () => ++calls === 1 ? check() : response);
    assert.equal(result.status, 503);
    assert.deepEqual(await result.json(), { error: "ARCHIVE_UNAVAILABLE" });
  }
});

test("requires every archive question permission and no upload grant", () => {
  const grants = ["archive.read", "archive.download", "archive.ask", "documents.ask"];
  assert.equal(allowedModule(grants, "archiveAsk"), true);
  for (const grant of grants) assert.equal(allowedModule(grants.filter((g) => g !== grant), "archiveAsk"), false);
});

test("limits the selection to distinct exact pairs", () => {
  for (const documents of [[], [pair, pair], [pair, { ...pair, version_id: id }],
    [pair, { ...pair, document_id: version }], [{ ...pair, filename: "fake" }]])
    assert.equal(parseQuestion({ ...input, documents }), null);
  assert.deepEqual(parseQuestion(input), input);
});

test("accepts explicit insufficient information and rejects uncited answers", () => {
  const empty = { ...reply, insufficient_information: true, citations: [] };
  assert.deepEqual(parseAnswer(empty, input), empty);
  assert.equal(parseAnswer({ ...reply, citations: [] }, input), null);
  assert.equal(parseAnswer({ ...reply, insufficient_information: true }, input), null);
});

test("validates the citation document, version, page and language", () => {
  for (const item of [{ ...citation, version_id: id }, { ...citation, document_id: company },
    { ...citation, page_number: 0 }, { ...citation, text: " " }])
    assert.equal(parseAnswer({ ...reply, citations: [item] }, input), null);
  assert.equal(parseAnswer({ ...reply, language: "it" }, input), null);
});
