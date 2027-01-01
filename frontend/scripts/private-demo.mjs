// Private development listener, with the actual production Next.js build.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer } from "node:https";
import { join } from "node:path";
import { once } from "node:events";
import next from "next";
import { allowedRequest } from "./private-demo-routes.mjs";

const origin = "https://localhost:3443";
const provider = "https://127.0.0.1:18443";
const { folder, pins, password, documents, serve } =
  JSON.parse(readFileSync(0, "utf8"));
const mark = (message) => console.log("PREVIEW: " + message);

const app = next({ dev: false, hostname: "localhost", port: 3443 });
const handle = app.getRequestHandler();
const server = createServer({
  key: readFileSync(join(folder, "app.key")),
  cert: readFileSync(join(folder, "app.crt")),
  requestTimeout: 360_000,
  headersTimeout: 15_000,
}, (req, res) => {
  if (!allowedRequest(req.headers.host, req.method, req.url)) {
    res.writeHead(404, { "Cache-Control": "no-store" }).end();
    return;
  }
  handle(req, res).catch(() => {
    if (!res.headersSent) res.writeHead(500);
    res.end();
  });
});

async function companyOptions(page) {
  return page.evaluate(async () => {
    const reply = await fetch("/api/business/companies", { method: "POST" });
    if (reply.status !== 200) throw new Error("Company lookup failed");
    return (await reply.json()).companies;
  });
}

async function selectCompany(page, choice) {
  return page.evaluate(async ({ id, context }) => {
    const response = await fetch("/api/business/select", {
      method: "POST",
      headers: { "X-Eporedia-Context": context, "X-Eporedia-Company": id },
    });
    if (!response.ok) throw new Error("Selection failed");
    return (await response.json()).context;
  }, choice);
}

async function archiveStatus(page, context) {
  return page.evaluate(async (value) => {
    const response = await fetch("/api/archive/list", {
      method: "POST",
      headers: { "X-Eporedia-Context": value, "Content-Type": "application/json" },
      body: JSON.stringify({ search: "", limit: 20, before: null }),
    });
    return response.status;
  }, context);
}

async function browserCheck() {
  const { chromium } = await import("@playwright/test");
  const browser = await chromium.launch({
    headless: true,
    args: [
      "--no-proxy-server",
      "--host-resolver-rules=MAP localhost 127.0.0.1",
      "--ignore-certificate-errors-spki-list=" + pins.join(","),
    ],
  });
  try {
    const context = await browser.newContext();
    try {
      await context.route("**/*", (route) =>
        [origin, provider].includes(new URL(route.request().url()).origin)
          ? route.continue() : route.abort());
      const page = await context.newPage();
      page.setDefaultTimeout(30_000);
      const account = origin + "/it/account";
      await page.goto(account);
      const signIn = page.getByRole("button", { name: "Accedi", exact: true });
      const signOut = page.getByRole("button", { name: "Esci", exact: true });
      await signIn.waitFor();
      const anonymous = await page.evaluate(async () =>
        (await fetch("/api/business/companies", { method: "POST" })).status);
      assert.equal(anonymous, 401);
      await signIn.click();
      await page.waitForURL((url) => url.origin === provider &&
        url.pathname === "/realms/eporedia-lab/protocol/openid-connect/auth");
      await page.locator("#username").fill("marta");
      await page.locator("#password").fill(password);
      await page.locator("#kc-login").click();
      await page.waitForURL(account);
      await signOut.waitFor();
      mark("Login verificato");
      const choices = await companyOptions(page);
      assert.equal(choices.length, 2);
      const active = await selectCompany(page, choices.find((row) => row.name === "Alfa Demo"));
      await page.goto(origin + "/it/archive");
      for (const document of documents) {
        await page.getByText(document.title, { exact: true }).waitFor();
      }
      mark("Catalogo sintetico visibile");

      // Check real encrypted download through the authenticated browser proxy.
      const first = documents[0];
      const download = await page.evaluate(async ({ active, first }) => {
        const response = await fetch("/api/archive/download", {
          method: "POST",
          headers: {
            "X-Eporedia-Context": active,
            "X-Eporedia-Document": first.document_id,
            "X-Eporedia-Version": first.version_id,
          },
        });
        return { status: response.status, cache: response.headers.get("cache-control"),
          bytes: [...new Uint8Array(await response.arrayBuffer())] };
      }, { active, first });
      assert.equal(download.status, 200);
      assert.equal(download.cache, "no-store");
      assert.equal(createHash("sha256").update(Buffer.from(download.bytes)).digest("hex"), first.sha256);
      mark("Download verificato byte per byte");

      const options = await companyOptions(page);
      const beta = await selectCompany(page, options.find((row) => row.name === "Beta Demo"));
      assert.equal(await archiveStatus(page, active), 403);
      assert.equal(await archiveStatus(page, beta), 403);
      await page.goto(origin + "/it/archive");
      assert.equal(await page.getByText(first.title, { exact: true }).count(), 0);
      mark("Isolamento aziendale verificato");
      await page.goto(account);
      await signOut.waitFor();
      await signOut.click();
      await signIn.waitFor();
      assert.equal(await archiveStatus(page, beta), 401);
      mark("Logout verificato");
    } finally {
      await context.close();
    }
  } finally {
    await browser.close();
  }
}

function holdPreview() {
  return new Promise((resolve) => {
    const timer = setTimeout(finish, 90 * 60 * 1000);
    function finish() {
      clearTimeout(timer);
      process.removeListener("SIGTERM", finish);
      process.removeListener("SIGINT", finish);
      resolve();
    }
    process.once("SIGTERM", finish);
    process.once("SIGINT", finish);
  });
}

try {
  await app.prepare();
  server.listen(3443, "127.0.0.1");
  await once(server, "listening");
  mark("READY");
  if (serve) await holdPreview();
  else {
    await browserCheck();
    mark("Controllo browser completato");
  }
} catch {
  mark("Controllo non superato");
  process.exitCode = 1;
} finally {
  if (server.listening) {
    server.close();
    server.closeAllConnections();
  }
  await app.close();
}
