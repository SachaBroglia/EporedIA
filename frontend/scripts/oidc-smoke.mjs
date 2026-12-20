// Disposable browser test for a production build of the actual Next.js frontend.
// Only the two Account pages, static assets and the four auth routes are served.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:https";
import { join } from "node:path";
import { once } from "node:events";
import next from "next";
import { chromium } from "@playwright/test";

const { folder, pins, passwords } = JSON.parse(readFileSync(0, "utf8"));
const origin = "https://localhost:3443";
const provider = "https://127.0.0.1:18443";
const routes = new Set([
  "/it/account", "/en/account", "/api/auth/login", "/api/auth/callback",
  "/api/auth/session", "/api/auth/logout", "/favicon.ico",
]);
const mark = (message) => console.log("LAB: " + message);
const app = next({ dev: false, hostname: "localhost", port: 3443 });
const handle = app.getRequestHandler();
const server = createServer({
  key: readFileSync(join(folder, "app.key")),
  cert: readFileSync(join(folder, "app.crt")),
}, (req, res) => {
  const path = req.url.split("?")[0];
  if (req.headers.host !== "localhost:3443" ||
      !(routes.has(path) || /^\/_next\/static\/[A-Za-z0-9._%/-]+$/.test(path)) ||
      path.includes("..") || /%2e|%2f|%5c/i.test(path)) {
    res.writeHead(404).end();
    return;
  }
  handle(req, res).catch(() => {
    if (!res.headersSent) res.writeHead(500);
    res.end();
  });
});

async function flow(browser, locale, user) {
  const context = await browser.newContext({ serviceWorkers: "block" });
  try {
    // Keep requests within the two temporary HTTPS origins.
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      return [origin, provider].includes(url.origin) ? route.continue() : route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(20000);
    const account = origin + "/" + locale + "/account";
    const button = (name) => page.getByRole("button", { name, exact: true });
    const signIn = button(locale === "it" ? "Accedi" : "Sign in");
    const signOut = button(locale === "it" ? "Esci" : "Sign out");
    mark(locale + " — caricamento Account");
    await page.goto(account);
    await signIn.waitFor();
    await signIn.click();
    await page.waitForURL((url) => url.origin === provider &&
      url.pathname === "/realms/eporedia-lab/protocol/openid-connect/auth");
    mark(locale + " — modulo Keycloak");
    const url = new URL(page.url());
    assert.equal(url.searchParams.get("redirect_uri"), origin + "/api/auth/callback");
    assert.equal(url.searchParams.get("code_challenge_method"), "S256");
    assert.ok(url.searchParams.get("code_challenge"));
    assert.equal(url.searchParams.has("client_secret"), false);
    await page.locator("#username").fill(user);
    await page.locator("#password").fill(passwords[user]);
    await page.locator("#kc-login").click();
    await page.waitForURL((url) => url.origin === origin &&
      url.pathname === "/" + locale + "/account");
    mark(locale + " — ritorno al frontend");
    const cookies = await context.cookies(origin);
    const session = cookies.find((item) => item.name === "__Host-eporedia-session");
    assert.equal(cookies.some((item) => item.name === "__Host-eporedia-login"), false);
    if (user === "ospite") {
      assert.equal(page.url(), account + "?notice=failed");
      await signIn.waitFor();
      assert.equal(session, undefined);
      mark("OK — utente privo di profilo EporedIA respinto");
      return;
    }
    assert.equal(page.url(), account);
    await signOut.waitFor();
    assert.ok(session?.secure && session.httpOnly && session.sameSite === "Lax");
    assert.equal(session.path, "/");
    await page.reload();
    await signOut.waitFor();
    mark(locale + " — sessione confermata dopo il ricaricamento");
    await signOut.click();
    await signIn.waitFor();
    assert.equal((await context.cookies(origin)).some(
      (item) => item.name === "__Host-eporedia-session"), false);
    await page.reload();
    await signIn.waitFor();
    mark(locale + " — logout confermato");
  } finally {
    await context.close();
  }
}

let browser;
try {
  mark("Avvio di Next.js in HTTPS locale");
  await app.prepare();
  server.listen(3443, "127.0.0.1");
  await once(server, "listening");
  mark("Avvio Chromium");
  browser = await chromium.launch({
    headless: true,
    args: [
      "--no-proxy-server",
      "--host-resolver-rules=MAP localhost 127.0.0.1",
      "--ignore-certificate-errors-spki-list=" + pins.join(","),
    ],
  });
  await flow(browser, "it", "marta");
  await flow(browser, "en", "marta");
  await flow(browser, "it", "ospite");
  mark("OK — controllo browser completato");
  process.exitCode = 0;
} catch {
  // Avoid printing browser errors, which may contain callback URLs or tokens.
  mark("Controllo non superato");
  process.exitCode = 1;
} finally {
  await browser?.close();
  if (server.listening) {
    server.close();
    server.closeAllConnections();
  }
  await app.close();
}
