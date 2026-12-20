/** Server-only transport primitives. Call only from server components/routes. */
import {
  COMPANY_HEADER, CONTEXT_HEADER, PROTECTED_HEADER, SESSION_COOKIE,
  isUuid, parseCompanies, parseContext,
} from "./business-contract";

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

async function boundedJson(response: Response): Promise<unknown> {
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
      if (size > 128 * 1024) throw new Error("Company response too large.");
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
