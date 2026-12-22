/** Server-only transport primitives. Call only from server components/routes. */
import { parseActivity } from "./activity-contract";
import { parseAnswer, parseQuestion } from "./archive-ask-contract";
import {
  COMPANY_HEADER, CONTEXT_HEADER, PROTECTED_HEADER, SESSION_COOKIE,
  ARCHIVE_MAX_ENVELOPE, ARCHIVE_REQUEST_HEADER, ARCHIVE_SITE_HEADER,
  isUuid, parseArchiveReceipt, parseCompanies, parseContext,
} from "./business-contract";
import { CATALOG_MAX_BODY, CATALOG_MAX_RESPONSE, parseCatalogPage } from "./archive-catalog-contract";

import { DOCUMENT_HEADER, VERSION_HEADER, downloadHeaders, readDownload } from "./archive-download-contract";

type Env = Record<string, string | undefined>;
type Work = "/generate" | "/rag/ask";
type Fetcher = typeof fetch;

export function demoEnabled(env: Env): boolean {
  return env.EPOREDIA_SYNTHETIC_DEMO === "1" &&
    !Object.keys(env).some((key) =>
      (key.startsWith("EPOREDIA_AUTH_") || key.startsWith("EPOREDIA_OIDC_") ||
        key.startsWith("EPOREDIA_BUSINESS_")) && env[key] !== undefined);
}

function loopback(value: string): URL {
  const url = new URL(value);
  if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" ||
      !url.port || url.href !== url.origin + "/") throw new Error("Invalid private service.");
  return url;
}

function fail(status: number) {
  const error = status === 401 ? "AUTHENTICATION_REQUIRED"
    : status === 403 ? "BUSINESS_ACCESS_DENIED"
    : status === 429 ? "TOO_MANY_REQUESTS"
    : status === 504 ? "REQUEST_TIMEOUT" : "BACKEND_UNAVAILABLE";
  return Response.json({ error }, { status, headers: { "Cache-Control": "no-store" } });
}

function credentials(request: Request, env: Env, needContext: boolean) {
  const service = loopback(env.EPOREDIA_BUSINESS_SERVICE_URL ?? "");
  const publicOrigin = new URL(env.EPOREDIA_AUTH_PUBLIC_ORIGIN ?? "");
  if (publicOrigin.protocol !== "https:" ||
      publicOrigin.origin !== env.EPOREDIA_AUTH_PUBLIC_ORIGIN) throw new Error("Invalid origin.");
  if (request.method !== "POST" || new URL(request.url).search ||
      request.headers.get("origin") !== publicOrigin.origin ||
      (request.headers.has("sec-fetch-site") && request.headers.get("sec-fetch-site") !== "same-origin")) return fail(403);
  const cookie = request.headers.get("cookie") ?? "";
  if (cookie.length > 8192) return fail(401);
  const matches = cookie.split(";").map((part) => part.trim())
    .filter((part) => part.split("=", 1)[0].trim() === SESSION_COOKIE);
  if (matches.length !== 1 || !new RegExp("^" + SESSION_COOKIE + "=[A-Za-z0-9_-]{43}$").test(matches[0])) return fail(401);
  const headers = new Headers({ Cookie: matches[0], Origin: publicOrigin.origin });
  if (request.headers.has("sec-fetch-site")) headers.set("Sec-Fetch-Site", request.headers.get("sec-fetch-site")!);
  const context = request.headers.get(CONTEXT_HEADER);
  if (needContext && !isUuid(context)) return fail(403);
  if (needContext && context) headers.set(CONTEXT_HEADER, context);
  return { service, headers };
}

async function discard(response: Response) {
  if (response.body && !response.body.locked) await response.body.cancel().catch(() => undefined);
}

async function boundedJson(response: Response, limit = 128 * 1024): Promise<unknown> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Missing response.");
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let size = 0;
  let text = "";
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > limit) throw new Error("Company response too large.");
      text += decoder.decode(part.value, { stream: true });
    }
    return JSON.parse(text + decoder.decode());
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

function status(response: Response, expected: number): number {
  if (response.headers.get(PROTECTED_HEADER) !== "1" ||
      response.headers.has("set-cookie") || response.headers.has("location")) return 503;
  if (response.status === expected) return expected;
  return [401, 403, 429, 504].includes(response.status) ? response.status : 503;
}

function requestOptions(request: Request, headers: Headers, timeout: number): RequestInit {
  return { method: "POST", headers, cache: "no-store", redirect: "error",
    signal: AbortSignal.any([request.signal, AbortSignal.timeout(timeout)]) };
}

export async function proxyCompanies(request: Request, operation: string, env: Env, send: Fetcher = fetch): Promise<Response> {
  if (operation !== "companies" && operation !== "select") return fail(404);
  try {
    const auth = credentials(request, env, operation === "select");
    if (auth instanceof Response) return auth;
    if (operation === "select") {
      const company = request.headers.get(COMPANY_HEADER);
      if (!isUuid(company)) return fail(403);
      auth.headers.set(COMPANY_HEADER, company);
    }
    const upstream = await send(new URL("/business/" + operation, auth.service), requestOptions(request, auth.headers, 10000));
    try {
      const code = status(upstream, 200);
      if (code !== 200) return fail(code);
      const data = await boundedJson(upstream);
      const parsed = operation === "select" ? parseContext(data) : parseCompanies(data);
      if (parsed === null) return fail(503);
      return Response.json(operation === "select" ? { context: parsed } : { companies: parsed },
        { headers: { "Cache-Control": "no-store" } });
    } finally { await discard(upstream); }
  } catch { return fail(503); }
}

type Prepared = { send: (body: string | FormData, timeout: number) => Promise<Response> };

/** Check permission before reading input, then use the exact same request context. */
export async function prepareBusiness(request: Request, path: Work, env: Env, send: Fetcher = fetch): Promise<Prepared | Response> {
  if (path !== "/generate" && path !== "/rag/ask") return fail(404);
  try {
    if (demoEnabled(env)) {
      const service = loopback(env.EPOREDIA_BACKEND_URL ?? "http://127.0.0.1:8000");
      return { send: (body, timeout) => {
        const headers = new Headers();
        if (typeof body === "string") headers.set("Content-Type", "application/json");
        return send(new URL(path, service), { ...requestOptions(request, headers, timeout), body });
      } };
    }
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if (request.headers.has(COMPANY_HEADER)) return fail(403);
    const preflight = new Headers(auth.headers);
    preflight.set("X-Eporedia-Operation", path);
    const check = await send(new URL("/business/check", auth.service), requestOptions(request, preflight, 10000));
    const code = status(check, 204);
    await discard(check);
    if (code !== 204) return fail(code);
    return { send: async (body, timeout) => {
      const headers = new Headers(auth.headers);
      if (typeof body === "string") headers.set("Content-Type", "application/json");
      const response = await send(new URL(path, auth.service), { ...requestOptions(request, headers, timeout), body });
      if (response.headers.get(PROTECTED_HEADER) !== "1" || response.headers.has("set-cookie") || response.headers.has("location")) {
        await discard(response);
        return fail(503);
      }
      return response;
    } };
  } catch (error) {
    return fail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  }
}

// Archive traffic never uses synthetic-demo or the original prototype service.
const archiveErrors: Record<number, string> = {
  400: "INVALID_REQUEST", 401: "AUTHENTICATION_REQUIRED",
  403: "BUSINESS_ACCESS_DENIED", 408: "REQUEST_TIMEOUT",
  413: "UPLOAD_TOO_LARGE", 415: "UNSUPPORTED_FORMAT",
  422: "INVALID_DOCUMENT", 429: "TOO_MANY_REQUESTS",
  503: "ARCHIVE_UNAVAILABLE", 504: "REQUEST_TIMEOUT",
};

function archiveFail(code: number): Response {
  const status = Object.hasOwn(archiveErrors, code) ? code : 503;
  return Response.json({ error: archiveErrors[status] }, {
    status, headers: { "Cache-Control": "no-store" },
  });
}

function archiveStatus(response: Response, expected: number): number {
  if (response.headers.get(PROTECTED_HEADER) !== "1" ||
      response.headers.has("set-cookie") || response.headers.has("location")) return 503;
  if (response.status === expected) return expected;
  return Object.hasOwn(archiveErrors, response.status) ? response.status : 503;
}

async function readArchiveEnvelope(
  request: Request, limit = ARCHIVE_MAX_ENVELOPE, timeout = 30000,
): Promise<ArrayBuffer | Response> {
  const type = request.headers.get("content-type")?.toLowerCase();
  if (type !== "application/json" && type !== "application/json; charset=utf-8") return archiveFail(415);
  const encoding = request.headers.get("content-encoding");
  if (encoding !== null && encoding !== "identity") return archiveFail(415);
  const header = request.headers.get("content-length");
  if (header !== null && !/^[0-9]{1,10}$/.test(header)) return archiveFail(400);
  const declared = header === null ? null : Number(header);
  if (declared !== null && declared > limit) return archiveFail(413);
  if (!request.body) return archiveFail(400);

  // The slot cap limits concurrent allocations; count bytes even for chunked input.
  const buffer = new Uint8Array(declared ?? limit);
  const reader = request.body.getReader();
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(timeout)]);
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal.addEventListener("abort", cancel, { once: true });
  let size = 0;
  try {
    for (;;) {
      signal.throwIfAborted();
      const part = await reader.read();
      signal.throwIfAborted();
      if (part.done) break;
      const next = size + part.value.byteLength;
      if (next > limit) return archiveFail(413);
      if (next > buffer.length) return archiveFail(400);
      buffer.set(part.value, size);
      size = next;
    }
    if (!size || (declared !== null && size !== declared)) return archiveFail(400);
    return buffer.buffer.slice(0, size);
  } catch (error) {
    return archiveFail(error instanceof Error && error.name === "TimeoutError" ? 408 : 400);
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
  }
}

let archiveInFlight = 0;

/** Validate the session and scope before consuming the bounded JSON envelope. */
export async function proxyArchiveUpload(
  request: Request, env: Env, send: Fetcher = fetch,
): Promise<Response> {
  let admitted = false;
  try {
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if (request.headers.has(COMPANY_HEADER)) return archiveFail(403);
    const requestId = request.headers.get(ARCHIVE_REQUEST_HEADER);
    const site = request.headers.get(ARCHIVE_SITE_HEADER);
    if (!isUuid(requestId) || (site !== null && !isUuid(site))) return archiveFail(400);
    if (site !== null) auth.headers.set(ARCHIVE_SITE_HEADER, site);

    if (archiveInFlight >= 2) return archiveFail(429);
    archiveInFlight += 1;
    admitted = true;
    const check = await send(new URL("/archive/check", auth.service),
      requestOptions(request, auth.headers, 10000));
    try {
      const code = archiveStatus(check, 204);
      if (code !== 204) return archiveFail(code);
    } finally { await discard(check); }

    const body = await readArchiveEnvelope(request);
    if (body instanceof Response) return body;
    const headers = new Headers(auth.headers);
    headers.set(ARCHIVE_REQUEST_HEADER, requestId);
    headers.set("Content-Type", "application/json");
    const upstream = await send(new URL("/archive/upload", auth.service), {
      ...requestOptions(request, headers, 75000), body,
    });
    try {
      const code = archiveStatus(upstream, 200);
      if (code !== 200) return archiveFail(code);
      const receipt = parseArchiveReceipt(await boundedJson(upstream), requestId);
      if (!receipt) return archiveFail(503);
      return Response.json(receipt, { headers: { "Cache-Control": "no-store" } });
    } finally { await discard(upstream); }
  } catch (error) {
    return archiveFail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  } finally {
    if (admitted) archiveInFlight -= 1;
  }
}

/** Read-only catalog. Search terms stay in the bounded body, never the URL. */
export async function proxyArchiveList(
  request: Request, env: Env, send: Fetcher = fetch,
): Promise<Response> {
  let admitted = false;
  try {
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if (request.headers.has(COMPANY_HEADER)) return archiveFail(403);
    if (request.headers.has(ARCHIVE_REQUEST_HEADER)) return archiveFail(400);
    const site = request.headers.get(ARCHIVE_SITE_HEADER);
    if (site !== null && !isUuid(site)) return archiveFail(400);
    if (site !== null) auth.headers.set(ARCHIVE_SITE_HEADER, site);

    if (archiveInFlight >= 2) return archiveFail(429);
    archiveInFlight += 1;
    admitted = true;
    const check = await send(new URL("/archive/read-check", auth.service),
      requestOptions(request, auth.headers, 10000));
    try {
      const code = archiveStatus(check, 204);
      if (code !== 204) return archiveFail(code);
    } finally { await discard(check); }

    const body = await readArchiveEnvelope(request, CATALOG_MAX_BODY, 10000);
    if (body instanceof Response) return body;
    const headers = new Headers(auth.headers);
    headers.set("Content-Type", "application/json");
    const upstream = await send(new URL("/archive/list", auth.service), {
      ...requestOptions(request, headers, 20000), body,
    });
    try {
      const code = archiveStatus(upstream, 200);
      if (code !== 200) return archiveFail(code);
      const page = parseCatalogPage(await boundedJson(upstream, CATALOG_MAX_RESPONSE), site ?? undefined);
      if (!page) return archiveFail(503);
      return Response.json(page, { headers: { "Cache-Control": "no-store" } });
    } finally { await discard(upstream); }
  } catch (error) {
    return archiveFail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  } finally {
    if (admitted) archiveInFlight -= 1;
  }
}

// Some server adapters represent an empty POST as a readable stream.
async function emptyDownloadBody(request: Request): Promise<boolean> {
  const reader = request.body?.getReader();
  if (!reader) return true;
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(2000)]);
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    for (;;) {
      signal.throwIfAborted();
      const part = await reader.read();
      signal.throwIfAborted();
      if (part.done) return true;
      if (part.value.byteLength) return false;
    }
  } catch {
    return false;
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
  }
}

/** Retrieve one verified attachment; never stream unvalidated upstream data. */
export async function proxyArchiveDownload(
  request: Request, env: Env, send: Fetcher = fetch,
): Promise<Response> {
  let admitted = false;
  try {
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if (request.headers.has(COMPANY_HEADER)) return archiveFail(403);
    const document = request.headers.get(DOCUMENT_HEADER);
    const version = request.headers.get(VERSION_HEADER);
    const site = request.headers.get(ARCHIVE_SITE_HEADER);
    if (!isUuid(document) || !isUuid(version) || (site !== null && !isUuid(site)) ||
        (request.headers.has("content-length") && request.headers.get("content-length") !== "0") ||
        ["range", "if-range", "transfer-encoding", "content-encoding", ARCHIVE_REQUEST_HEADER]
          .some((key) => request.headers.has(key))) return archiveFail(400);
    if (site !== null) auth.headers.set(ARCHIVE_SITE_HEADER, site);
    auth.headers.set(DOCUMENT_HEADER, document);
    auth.headers.set(VERSION_HEADER, version);
    if (archiveInFlight >= 2) return archiveFail(429);
    archiveInFlight += 1;
    admitted = true;
    if (!await emptyDownloadBody(request)) return archiveFail(400);
    const options = requestOptions(request, auth.headers, 30000);
    const upstream = await send(new URL("/archive/download", auth.service), options);
    try {
      const code = archiveStatus(upstream, 200);
      if (code !== 200) return archiveFail(code);
      const info = downloadHeaders(upstream, document, version);
      if (!info) return archiveFail(503);
      const bytes = await readDownload(upstream, info.size, options.signal!);
      return new Response(bytes, { headers: {
        "Content-Type": "application/octet-stream",
        "Content-Length": String(info.size),
        "Content-Disposition": info.attachment,
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        [COMPANY_HEADER]: info.company,
        [DOCUMENT_HEADER]: document,
        [VERSION_HEADER]: version,
      } });
    } finally { await discard(upstream); }
  } catch (error) {
    return archiveFail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  } finally {
    if (admitted) archiveInFlight -= 1;
  }
}

/** Send only a bounded question and archive references to the protected listener. */
export async function proxyArchiveAsk(
  request: Request, env: Env, send: Fetcher = fetch,
): Promise<Response> {
  let admitted = false;
  try {
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if (request.headers.has(COMPANY_HEADER)) return archiveFail(403);
    const site = request.headers.get(ARCHIVE_SITE_HEADER);
    if (site !== null && !isUuid(site)) return archiveFail(400);
    if (site) auth.headers.set(ARCHIVE_SITE_HEADER, site);
    if (archiveInFlight >= 2) return archiveFail(429);
    archiveInFlight += 1;
    admitted = true;
    const check = await send(new URL("/archive/read-check", auth.service),
      requestOptions(request, auth.headers, 10000));
    try {
      const code = archiveStatus(check, 204);
      if (code !== 204) return archiveFail(code);
    } finally { await discard(check); }
    const body = await readArchiveEnvelope(request, 16384, 10000);
    if (body instanceof Response) return body;
    let input;
    try {
      input = parseQuestion(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(body)));
    } catch { return archiveFail(400); }
    if (!input) return archiveFail(400);
    const headers = new Headers(auth.headers);
    headers.set("Content-Type", "application/json");
    const upstream = await send(new URL("/archive/ask", auth.service), {
      ...requestOptions(request, headers, 300000), body,
    });
    try {
      const code = archiveStatus(upstream, 200);
      if (code !== 200) return archiveFail(code);
      const reply = parseAnswer(await boundedJson(upstream, 256 * 1024), input);
      if (!reply) return archiveFail(503);
      return Response.json(reply, { headers: { "Cache-Control": "no-store" } });
    } finally { await discard(upstream); }
  } catch (error) {
    return archiveFail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  } finally {
    if (admitted) archiveInFlight -= 1;
  }
}

/** One authenticated, bodyless read. Never forward a requested company or site. */
export async function proxyActivity(request: Request, env: Env, send: Fetcher = fetch): Promise<Response> {
  try {
    const auth = credentials(request, env, true);
    if (auth instanceof Response) return auth;
    if ([COMPANY_HEADER, ARCHIVE_SITE_HEADER, "transfer-encoding", "content-encoding"]
        .some((key) => request.headers.has(key)) ||
        (request.headers.get("content-length") ?? "0") !== "0" ||
        !await emptyDownloadBody(request)) return fail(403);
    const context = auth.headers.get(CONTEXT_HEADER);
    if (!context) return fail(403);
    const upstream = await send(new URL("/audit/recent", auth.service),
      requestOptions(request, auth.headers, 10000));
    try {
      const code = status(upstream, 200);
      if (code !== 200) return fail(code);
      if (upstream.headers.get("content-type")?.split(";")[0].trim() !== "application/json") return fail(503);
      const events = parseActivity(await boundedJson(upstream, 32 * 1024), context);
      if (!events) return fail(503);
      return Response.json({ context, events }, { headers: {
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
      } });
    } finally { await discard(upstream); }
  } catch (error) {
    return fail(error instanceof Error && error.name === "TimeoutError" ? 504 : 503);
  }
}
