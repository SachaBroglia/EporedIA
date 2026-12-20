import assert from "node:assert/strict";
import { test } from "vitest";
import { proxyAuth } from "./auth-proxy";

const origin = "https://app.example.invalid";
const provider = "https://identity.example.invalid/authorize";
const env = {
  EPOREDIA_AUTH_SERVICE_URL: "http://127.0.0.1:8001",
  EPOREDIA_AUTH_PUBLIC_ORIGIN: origin,
  EPOREDIA_AUTH_AUTHORIZATION_ENDPOINT: provider,
};
const LOGIN = "__Host-eporedia-login";
const SESSION = "__Host-eporedia-session";
const LANG = "__Host-eporedia-auth-language";
const token = "a".repeat(43);
const attrs = "; Path=/; Secure; HttpOnly; SameSite=lax; Max-Age=";
const loginCookie = LOGIN + "=" + token + attrs + "300";
const sessionCookie = SESSION + "=" + token + attrs + "28800";
const clear = (name: string) => name + '=""' + attrs + "0";
const okBody = { authenticated: true, user_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" };

function request(op: string, method = "GET", headers: Record<string, string> = {}) {
  return new Request(origin + "/api/auth/" + op, { method, headers });
}

function reply(status: number, location?: string, cookies: string[] = []) {
  const headers = new Headers();
  if (location) headers.set("Location", location);
  for (const cookie of cookies) headers.append("Set-Cookie", cookie);
  return new Response(null, { status, headers });
}

function never(): never { throw new Error("Unexpected upstream access"); }

test("unknown operation is not forwarded", async () => {
  const result = await proxyAuth(request("generate"), "generate", env, never);
  assert.equal(result.status, 404);
});

test("authentication service is disabled without configuration", async () => {
  const result = await proxyAuth(request("session"), "session", {}, never);
  assert.equal(result.status, 503);
});

test("refuses a request-selected or non-loopback backend", async () => {
  const result = await proxyAuth(request("session"), "session", { ...env, EPOREDIA_AUTH_SERVICE_URL: "http://evil.invalid:8001" }, never);
  assert.equal(result.status, 503);
});

test("rejects foreign origin before posting", async () => {
  const result = await proxyAuth(request("login?locale=it", "POST", { Origin: "https://evil.invalid" }), "login", env, never);
  assert.equal(result.status, 403);
});

test("rejects missing origin", async () => {
  const result = await proxyAuth(request("logout", "POST"), "logout", env, never);
  assert.equal(result.status, 403);
});

test("rejects contradictory fetch metadata", async () => {
  const result = await proxyAuth(request("logout", "POST", { Origin: origin, "Sec-Fetch-Site": "cross-site" }), "logout", env, never);
  assert.equal(result.status, 403);
});

test("rejects unsupported method", async () => {
  assert.equal((await proxyAuth(request("logout"), "logout", env, never)).status, 405);
});

test("login only accepts supported language query", async () => {
  const result = await proxyAuth(request("login?locale=https://evil.invalid", "POST", { Origin: origin }), "login", env, never);
  assert.equal(result.headers.get("location"), origin + "/it/account?notice=failed");
});

test("login forwards only credential cookies and browser origin", async () => {
  const incoming = request("login?locale=en", "POST", {
    Origin: origin, "Sec-Fetch-Site": "same-origin", Cookie: "unrelated=secret; " + SESSION + "=" + token,
    Authorization: "Bearer forbidden", "X-Forwarded-Host": "evil.invalid",
  });
  const result = await proxyAuth(incoming, "login", env, async (url, init) => {
    assert.equal(String(url), "http://127.0.0.1:8001/auth/login");
    assert.equal(init?.redirect, "manual");
    assert.equal(init?.cache, "no-store");
    const headers = new Headers(init?.headers);
    assert.equal(headers.get("cookie"), SESSION + "=" + token);
    assert.equal(headers.get("origin"), origin);
    assert.equal(headers.get("authorization"), null);
    assert.equal(headers.get("x-forwarded-host"), null);
    return reply(303, provider + "?state=synthetic", [loginCookie]);
  });
  assert.equal(result.status, 303);
  assert.equal(result.headers.get("location"), provider + "?state=synthetic");
  assert.equal(result.headers.getSetCookie().length, 2);
  assert.ok(result.headers.getSetCookie()[1].startsWith(LANG + "=en"));
  assert.equal(result.headers.get("cache-control"), "no-store");
});

test("blocks an unexpected authorization redirect", async () => {
  const result = await proxyAuth(request("login?locale=en", "POST", { Origin: origin }), "login", env,
    async () => reply(303, "https://evil.invalid/authorize?code=x", [loginCookie]));
  assert.equal(result.headers.get("location"), origin + "/en/account?notice=unavailable");
  assert.equal(result.headers.getSetCookie().length, 0);
});

test("callback forwards the raw query and returns separate cookies to a localized clean page", async () => {
  const result = await proxyAuth(request("callback?state=synthetic&code=a%2Bb", "GET", { Cookie: LANG + "=en; " + LOGIN + "=" + token }), "callback", env,
    async (url, init) => {
      assert.equal(String(url), "http://127.0.0.1:8001/auth/callback?state=synthetic&code=a%2Bb");
      assert.equal(new Headers(init?.headers).get("cookie"), LOGIN + "=" + token);
      return reply(303, origin + "/api/auth/session", [sessionCookie, clear(LOGIN)]);
    });
  assert.equal(result.headers.get("location"), origin + "/en/account");
  assert.equal(result.headers.getSetCookie().length, 3);
  assert.ok(result.headers.getSetCookie().includes(sessionCookie));
  assert.equal(result.headers.get("referrer-policy"), "no-referrer");
});

test("callback on provider failure keeps current session and cleans URL", async () => {
  const result = await proxyAuth(request("callback?code=private"), "callback", env,
    async () => reply(303, origin + "/api/auth/failed", [clear(LOGIN)]));
  assert.equal(result.headers.get("location"), origin + "/it/account?notice=failed");
  assert.ok(!result.headers.getSetCookie().some((cookie) => cookie.startsWith(SESSION)));
});

test("callback transport failure strips raw code and clears only transient cookies", async () => {
  const result = await proxyAuth(request("callback?code=private"), "callback", env, async () => { throw new Error("sensitive"); });
  assert.equal(result.headers.get("location"), origin + "/it/account?notice=unavailable");
  assert.ok(!result.headers.getSetCookie().some((cookie) => cookie.startsWith(SESSION)));
  assert.equal(await result.text(), "");
});

test("callback rejects arbitrary destination", async () => {
  const result = await proxyAuth(request("callback?code=private"), "callback", env,
    async () => reply(303, origin + "/api/auth/session?code=private", [sessionCookie, clear(LOGIN)]));
  assert.equal(result.headers.get("location"), origin + "/it/account?notice=unavailable");
});

test("callback refuses malformed or foreign cookies", async () => {
  for (const cookie of [sessionCookie + "; Domain=example.invalid", "other=x", sessionCookie.replace("; Secure", "")]) {
    const result = await proxyAuth(request("callback?code=private"), "callback", env,
      async () => reply(303, origin + "/api/auth/session", [cookie, clear(LOGIN)]));
    assert.equal(result.headers.get("location"), origin + "/it/account?notice=unavailable");
    assert.ok(!result.headers.getSetCookie().some((value) => value.startsWith(SESSION)));
  }
});

test("callback requires both session and binding cookies", async () => {
  const result = await proxyAuth(request("callback?code=private"), "callback", env,
    async () => reply(303, origin + "/api/auth/session", [sessionCookie]));
  assert.equal(result.headers.get("location"), origin + "/it/account?notice=unavailable");
});

test("session returns only authentication status", async () => {
  const result = await proxyAuth(request("session"), "session", env, async () => Response.json(okBody));
  assert.equal(result.status, 200);
  assert.deepEqual(await result.json(), { authenticated: true });
});

test("malformed success fails closed", async () => {
  const result = await proxyAuth(request("session"), "session", env, async () => Response.json({ authenticated: true }));
  assert.equal(result.status, 503);
});

test("oversized session response fails closed", async () => {
  const result = await proxyAuth(request("session"), "session", env, async () => Response.json({ ...okBody, extra: "x".repeat(5000) }));
  assert.equal(result.status, 503);
});

test("unauthenticated session preserves cookie clearing", async () => {
  const result = await proxyAuth(request("session"), "session", env, async () => reply(401, undefined, [clear(SESSION)]));
  assert.equal(result.status, 401);
  assert.deepEqual(result.headers.getSetCookie(), [clear(SESSION)]);
});

test("duplicate credentials are not silently deduplicated", async () => {
  const value = SESSION + "=" + token + "; " + SESSION + "=" + token;
  const result = await proxyAuth(request("session", "GET", { Cookie: value }), "session", env, async (_, init) => {
    assert.equal(new Headers(init?.headers).get("cookie"), value);
    return reply(401);
  });
  assert.equal(result.status, 401);
});

test("rate limit does not claim successful logout or clear session", async () => {
  const result = await proxyAuth(request("logout", "POST", { Origin: origin }), "logout", env,
    async () => new Response(null, { status: 429, headers: { "Retry-After": "2" } }));
  assert.equal(result.status, 429);
  assert.equal(result.headers.get("retry-after"), "2");
  assert.equal(result.headers.getSetCookie().length, 0);
});

test("logout success preserves both clearing cookies", async () => {
  const result = await proxyAuth(request("logout", "POST", { Origin: origin }), "logout", env,
    async () => reply(204, undefined, [clear(SESSION), clear(LOGIN)]));
  assert.equal(result.status, 204);
  assert.equal(result.headers.getSetCookie().length, 3);
});

test("logout missing required clear cookies fails closed", async () => {
  const result = await proxyAuth(request("logout", "POST", { Origin: origin }), "logout", env, async () => reply(204));
  assert.equal(result.status, 503);
});

test("session and logout reject arbitrary query strings", async () => {
  assert.equal((await proxyAuth(request("session?token=x"), "session", env, never)).status, 400);
  assert.equal((await proxyAuth(request("logout?return=x", "POST", { Origin: origin }), "logout", env, never)).status, 400);
});
