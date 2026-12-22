// Disposable browser test for a production build of the actual Next.js frontend.
// Allow only the explicitly tested pages, API operations and static assets.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:https";
import { join } from "node:path";
import { once } from "node:events";
import { randomUUID } from "node:crypto";
import next from "next";
import { chromium, expect } from "@playwright/test";

const { folder, pins, passwords } = JSON.parse(readFileSync(0, "utf8"));
const origin = "https://localhost:3443";
const provider = "https://127.0.0.1:18443";
const routes = new Set([
  "/it", "/en", "/it/account", "/en/account", "/api/auth/login", "/api/auth/callback",
  "/api/auth/session", "/api/auth/logout", "/favicon.ico",
  "/it/assistant", "/en/assistant", "/it/documents", "/en/documents",
  "/api/business/companies", "/api/business/select", "/api/generate", "/api/rag/ask",
  "/it/activity", "/en/activity", "/api/audit/recent",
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

const synthetic = "EporedIA synthetic protected answer.";

async function choices(page) {
  return page.evaluate(async () => {
    const reply = await fetch("/api/business/companies", { method: "POST" });
    if (reply.status !== 200) throw new Error("Company lookup failed");
    return (await reply.json()).companies;
  });
}

async function askStatus(page, companyContext) {
  return page.evaluate(async (value) => {
    const headers = { "Content-Type": "application/json" };
    if (value) headers["X-Eporedia-Context"] = value;
    const reply = await fetch("/api/generate", {
      method: "POST", headers,
      body: JSON.stringify({ prompt: "Synthetic question", language: "en" }),
    });
    return reply.status;
  }, companyContext);
}

async function documentStatus(page, companyContext) {
  return page.evaluate(async (value) => {
    const form = new FormData();
    form.set("question", "Synthetic question");
    form.set("language", "en");
    // Valid multipart structure, deliberately invalid PDF content.
    form.append("files", new File(["invalid PDF"], "synthetic.pdf", { type: "application/pdf" }));
    const headers = {};
    if (value) headers["X-Eporedia-Context"] = value;
    const reply = await fetch("/api/rag/ask", {
      method: "POST", headers, body: form,
    });
    return reply.status;
  }, companyContext);
}

async function reviewStatus(page, companyContext) {
  return page.evaluate(async (value) => {
    const headers = {};
    if (value) headers["X-Eporedia-Context"] = value;
    const reply = await fetch("/api/audit/recent", { method: "POST", headers });
    return reply.status;
  }, companyContext);
}

async function activityWorkflow(page, locale, current, picker, confirm) {
  const title = locale === "it" ? "Registro attività" : "Activity log";
  const link = page.locator(`#app-navigation a[href="/${locale}/activity"]`);
  const table = page.getByRole("table", { name: title, exact: true });
  const deniedMessage = page.getByText(locale === "it" ?
    "Non hai i permessi necessari per questo modulo." :
    "You do not have the required permissions for this module.", { exact: true });
  const unknown = randomUUID();
  const refused = await page.evaluate(async ({ context, unknown }) => {
    const reply = await fetch("/api/business/select", {
      method: "POST",
      headers: { "X-Eporedia-Context": context, "X-Eporedia-Company": unknown },
    });
    return reply.status;
  }, { context: current.context, unknown });
  assert.equal(refused, 403);
  mark(locale + " — apertura registro attività");
  const [response] = await Promise.all([
    page.waitForResponse((reply) => reply.url() === origin + "/api/audit/recent" &&
      reply.request().method() === "POST"),
    page.goto(origin + "/" + locale + "/activity").then((reply) => {
      mark(locale + " — pagina registro HTTP " + (reply?.status() ?? "assente"));
      return reply;
    }),
  ]);
  mark(locale + " — API registro HTTP " + response.status());
  assert.equal(response.status(), 200);
  assert.match(response.headers()["cache-control"] ?? "", /(?:^|,\s*)no-store(?:\s*,|$)/i);
  const data = await response.json();
  assert.equal(data.context, current.context);
  assert.ok(data.events.length > 0 && data.events.length <= 50);
  assert.ok(data.events.every((row) => row.company_id === current.id));
  assert.ok(!JSON.stringify(data).includes(unknown));
  assert.ok(data.events.some((row) => row.action === "assistant.generate" &&
    row.outcome === "success"));
  const rejected = data.events.find((row) => row.action === "company.select" &&
    row.outcome === "denied");
  assert.ok(rejected && rejected.resource_id === current.id);
  mark(locale + " — contenuto e isolamento risposta verificati");
  await link.waitFor();
  await table.waitFor();
  mark(locale + " — tabella visibile");
  await page.getByRole("button", {
    name: locale === "it" ? /^Negate\b/ : /^Denied\b/,
  }).click();
  await page.getByRole("searchbox").fill(rejected.id);
  await expect(table.locator("tbody tr")).toHaveCount(1);
  mark(locale + " — filtro esito e ricerca per ID verificati");
  await table.getByRole("button", { expanded: false }).click();
  await table.getByText(rejected.id, { exact: true }).waitFor();
  await expect(table.getByText(current.id, { exact: true }).first()).toBeVisible();
  mark(locale + " — dettaglio evento verificato");
  await page.getByRole("searchbox").fill("no-synthetic-match");
  await expect(page.getByRole("status").filter({
    hasText: locale === "it" ? "Nessun evento corrisponde ai filtri." :
      "No events match these filters.",
  })).toBeVisible();
  await expect(table).toHaveCount(0);
  await page.getByRole("button", { name: locale === "it" ? "Azzera filtri" : "Clear filters" }).click();
  await table.waitFor();
  mark(locale + " — azzeramento filtri verificato");
  const [refresh] = await Promise.all([
    page.waitForResponse((reply) => reply.url() === origin + "/api/audit/recent"),
    page.getByRole("button", { name: locale === "it" ? "Aggiorna" : "Refresh", exact: true }).click(),
  ]);
  mark(locale + " — aggiornamento registro HTTP " + refresh.status());
  assert.equal(refresh.status(), 200);
  assert.ok((await refresh.json()).events.some((row) => row.action === "audit.read" &&
    row.outcome === "success"));
  await table.waitFor();
  mark(locale + " — eventi, dettagli, filtri e consultazioni verificati");

  await picker.selectOption({ label: "Beta Demo" });
  await confirm.click();
  await deniedMessage.waitFor();
  await expect(table).toHaveCount(0);
  await expect(link).toHaveCount(0);
  mark(locale + " — schermata rimossa al cambio azienda");
  const beta = (await choices(page)).find((item) => item.selected);
  assert.equal(beta.name, "Beta Demo");
  assert.equal(await reviewStatus(page, current.context), 403);
  assert.equal(await reviewStatus(page, beta.context), 403);
  await page.reload();
  await deniedMessage.waitFor();
  await expect(table).toHaveCount(0);
  await expect(link).toHaveCount(0);
  await picker.selectOption({ label: "Alfa Demo" });
  await confirm.click();
  await table.waitFor();
  const restored = (await choices(page)).find((item) => item.selected);
  assert.equal(restored.id, current.id);
  assert.notEqual(restored.context, current.context);
  assert.equal(await reviewStatus(page, current.context), 403);
  mark(locale + " — isolamento registro, URL diretta e contesto obsoleto verificati");
  return restored.context;
}

async function workspace(page, locale, account) {
  const assistant = origin + "/" + locale + "/assistant";
  const confirm = page.getByRole("button", { name: locale === "it" ? "Conferma azienda" : "Confirm company", exact: true });
  const picker = page.getByRole("combobox");
  const input = page.locator("#assistant-prompt");
  await page.goto(assistant);
  await picker.waitFor();
  const options = await choices(page);
  assert.equal(options.length, 2);
  assert.equal(options.some((item) => item.selected), false);
  assert.ok(options.every((item) => item.permissions.length === 0));
  assert.equal(await page.locator(`#app-navigation a[href="/${locale}/assistant"]`).count(), 0);
  assert.equal(await input.count(), 0);
  assert.equal(await askStatus(page, options[0].context), 403);
  await picker.selectOption({ label: "Alfa Demo" });
  await confirm.click();
  await input.waitFor();
  const current = (await choices(page)).find((item) => item.selected);
  assert.equal(current.name, "Alfa Demo");
  assert.ok(current.permissions.includes("assistant.generate"));
  assert.ok(current.permissions.includes("audit.read"));
  await page.locator(`#app-navigation a[href="/${locale}/assistant"]`).waitFor();
  await page.locator(`#app-navigation a[href="/${locale}/documents"]`).waitFor();
  await input.fill("Synthetic question");
  await page.locator("form button[type=submit]").click();
  await page.getByText(synthetic, { exact: true }).waitFor();
  mark(locale + " — risposta IA protetta ricevuta");
  await picker.selectOption({ label: "Beta Demo" });
  await confirm.click();
  await page.getByText((locale === "it" ? "Azienda attiva: " : "Active company: ") + "Beta Demo", { exact: true }).waitFor();
  await input.waitFor({ state: "detached" });
  await page.getByText(locale === "it" ?
    "Non hai i permessi necessari per questo modulo." :
    "You do not have the required permissions for this module.", { exact: true }).waitFor();
  assert.equal(await page.locator(`#app-navigation a[href="/${locale}/assistant"]`).count(), 0);
  assert.equal(await page.locator(`#app-navigation a[href="/${locale}/documents"]`).count(), 0);
  const switched = (await choices(page)).find((item) => item.selected);
  assert.equal(switched.name, "Beta Demo");
  assert.deepEqual(switched.permissions, []);
  assert.notEqual(switched.context, current.context);
  assert.equal(await page.getByText(synthetic, { exact: true }).count(), 0);
  assert.equal(await askStatus(page, current.context), 403);
  assert.equal(await askStatus(page, switched.context), 403);
  assert.equal(await documentStatus(page, switched.context), 403);
  await page.goto(origin + "/" + locale);
  await picker.waitFor();
  assert.equal(await page.locator(`a[href="/${locale}/assistant"]`).count(), 0);
  assert.equal(await page.locator(`a[href="/${locale}/documents"]`).count(), 0);
  mark(locale + " — cambio azienda, menu e richieste vietate verificati");
  await picker.selectOption({ label: "Alfa Demo" });
  await confirm.click();
  await page.getByText((locale === "it" ? "Azienda attiva: " : "Active company: ") + "Alfa Demo", { exact: true }).waitFor();
  await page.locator(`main a[href="/${locale}/assistant"]`).waitFor();
  await page.locator(`main a[href="/${locale}/documents"]`).waitFor();
  const restored = (await choices(page)).find((item) => item.selected);
  assert.notEqual(restored.context, current.context);
  assert.equal(await askStatus(page, current.context), 403);
  await page.goto(origin + "/" + locale + "/documents");
  await page.getByRole("combobox").waitFor();
  await page.locator("input[type=file]").first().waitFor({ state: "attached" });
  const badDocument = await documentStatus(page, restored.context);
  assert.ok([415, 422].includes(badDocument));
  mark(locale + " — validazione documento nel contesto autorizzato");
  const finalContext = await activityWorkflow(page, locale, restored, picker, confirm);
  await page.goto(account);
  return finalContext;
}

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
    assert.equal(await askStatus(page, null), 401);
    assert.equal(await documentStatus(page, null), 401);
    assert.equal(await reviewStatus(page, null), 401);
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
    const previousContext = await workspace(page, locale, account);
    await signOut.waitFor();
    await signOut.click();
    await signIn.waitFor();
    assert.equal((await context.cookies(origin)).some(
      (item) => item.name === "__Host-eporedia-session"), false);
    await page.reload();
    await signIn.waitFor();
    assert.equal(await askStatus(page, previousContext), 401);
    assert.equal(await documentStatus(page, previousContext), 401);
    assert.equal(await reviewStatus(page, previousContext), 401);
    mark(locale + " — logout e blocco API confermati");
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
} catch (error) {
  // Avoid printing browser errors, which may contain callback URLs or tokens.
  const category = error?.name === "TimeoutError" ? "attesa scaduta" :
    error?.name === "AssertionError" ? "asserzione fallita" : "controllo browser fallito";
  mark("Controllo non superato (" + category + ")");
  process.exitCode = 1;
} finally {
  await browser?.close();
  if (server.listening) {
    server.close();
    server.closeAllConnections();
  }
  await app.close();
}
