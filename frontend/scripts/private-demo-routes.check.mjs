import assert from "node:assert/strict";
import { test } from "node:test";
import { allowedRequest } from "./private-demo-routes.mjs";

const host = "localhost:3443";
test("allows protected pages and localized Next navigation", () => {
  for (const path of ["/", "/it/assistant", "/en/archive?_rsc=abc", "/it/activity",
    "/_next/static/chunks/main-a1b2.js", "/favicon.ico"]) {
    assert.equal(allowedRequest(host, "GET", path), true);
  }
});
test("allows exactly the required protected operations", () => {
  for (const path of ["/api/business/select", "/api/archive/list", "/api/archive/download",
    "/api/archive/ask", "/api/auth/logout", "/api/generate", "/api/rag/ask"]) {
    assert.equal(allowedRequest(host, "POST", path), true);
  }
  assert.equal(allowedRequest(host, "GET", "/api/auth/callback?code=example"), true);
});
test("rejects foreign hosts and direct private backend routes", () => {
  assert.equal(allowedRequest("example.invalid", "GET", "/it"), false);
  assert.equal(allowedRequest("127.0.0.1:3443", "GET", "/it"), false);
  for (const path of ["/api/unknown", "/archive/download", "/docs", "/openapi.json"]) {
    assert.equal(allowedRequest(host, "POST", path), false);
    assert.equal(allowedRequest(host, "GET", path), false);
  }
});
test("rejects wrong methods and traversal", () => {
  assert.equal(allowedRequest(host, "GET", "/api/archive/download"), false);
  assert.equal(allowedRequest(host, "PUT", "/api/health"), false);
  assert.equal(allowedRequest(host, "HEAD", "/api/auth/callback?code=example"), false);
  assert.equal(allowedRequest(host, "POST", "/it"), false);
  for (const path of ["/_next/static/../x", "/_next/static/%2e%2e/x",
    "/_next/static/%2fx", "/_next/static/%5cx", "/_next/static/\\x", "//it"]) {
    assert.equal(allowedRequest(host, "GET", path), false);
  }
});
