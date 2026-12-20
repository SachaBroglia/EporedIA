/** Server-side transport for the isolated authentication service. */
const LOGIN = "__Host-eporedia-login";
const SESSION = "__Host-eporedia-session";
const LANGUAGE = "__Host-eporedia-auth-language";
const MAX_COOKIE = 8192;
const MAX_QUERY = 16384;
const MAX_JSON = 4096;

type Locale = "it" | "en";
type Operation = "login" | "callback" | "session" | "logout";
type Config = { service: URL; origin: string; authorization: URL };
type Fetcher = typeof fetch;

export function readAuthConfig(env: Record<string, string | undefined>): Config {
  const service = new URL(env.EPOREDIA_AUTH_SERVICE_URL ?? "");
  const publicUrl = new URL(env.EPOREDIA_AUTH_PUBLIC_ORIGIN ?? "");
  const authorization = new URL(env.EPOREDIA_AUTH_AUTHORIZATION_ENDPOINT ?? "");
  // Initial local deployment: only the explicitly configured loopback listener.
  if (
    service.protocol !== "http:" || service.hostname !== "127.0.0.1" ||
    !service.port || service.href !== service.origin + "/" ||
    publicUrl.protocol !== "https:" || publicUrl.href !== publicUrl.origin + "/" ||
    authorization.protocol !== "https:" || authorization.username ||
    authorization.password || authorization.search || authorization.hash ||
    env.EPOREDIA_AUTH_PUBLIC_ORIGIN !== publicUrl.origin
  ) {
    throw new Error("Invalid authentication configuration.");
  }
  return { service, origin: publicUrl.origin, authorization };
}

function headersForBrowser(): Headers {
  return new Headers({
    "Cache-Control": "no-store",
    Pragma: "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
  });
}

function json(status: number, authenticated = false, retry?: string): Response {
  const headers = headersForBrowser();
  if (retry && /^\d{1,5}$/.test(retry)) headers.set("Retry-After", retry);
  return Response.json({ authenticated }, { status, headers });
}

function account(config: Config, locale: Locale, notice?: string): Response {
  const headers = headersForBrowser();
  headers.set("Location", config.origin + "/" + locale + "/account" +
    (notice ? "?notice=" + notice : ""));
  return new Response(null, { status: 303, headers });
}

function fields(cookie: string, name: string): string[] {
  return cookie.split(";").map((part) => part.trim())
    .filter((part) => part.split("=", 1)[0].trim() === name);
}

function callbackLocale(cookie: string): Locale {
  const values = fields(cookie, LANGUAGE);
  return values.length === 1 && values[0] === LANGUAGE + "=en" ? "en" : "it";
}

function languageCookie(locale: Locale, clear = false): string {
  return LANGUAGE + "=" + (clear ? "" : locale) +
    "; Path=/; Max-Age=" + (clear ? "0" : "300") +
    "; Secure; HttpOnly; SameSite=Lax";
}

function trustedCookies(response: Response, expected: Record<string, "set" | "clear">, required = true): string[] {
  const seen = new Set<string>();
  const result = response.headers.getSetCookie();
  for (const cookie of result) {
    const [pair, ...attributes] = cookie.split(";");
    const [name, value, ...extra] = pair.split("=");
    const normalized = attributes.map((part) => part.trim().toLowerCase());
    const clear = expected[name] === "clear";
    const maxAge = clear ? "max-age=0" : name === LOGIN ? "max-age=300" : "max-age=28800";
    const validValue = clear ? value === '""' || value === "" : /^[A-Za-z0-9_-]{43}$/.test(value ?? "");
    const attributeNames = normalized.map((part) => part.split("=", 1)[0]);
    if (!Object.hasOwn(expected, name) || seen.has(name) || extra.length || !validValue ||
      new Set(attributeNames).size !== attributeNames.length ||
      !["path=/", "secure", "httponly", "samesite=lax", maxAge].every((part) => normalized.includes(part)) ||
      normalized.some((part) => !["path=/", "secure", "httponly", "samesite=lax", maxAge].includes(part) &&
        !(clear && part.startsWith("expires=")))) {
      throw new Error("Invalid authentication cookie response.");
    }
    seen.add(name);
  }
  if (required && seen.size !== Object.keys(expected).length) throw new Error("Missing authentication cookie.");
  return result;
}

async function authenticated(response: Response): Promise<boolean> {
  if (!response.headers.get("content-type")?.startsWith("application/json") || !response.body) return false;
  const reader = response.body.getReader();
  let total = 0;
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let body = "";
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      total += chunk.value.byteLength;
      if (total > MAX_JSON) throw new Error("Authentication response too large.");
      body += decoder.decode(chunk.value, { stream: true });
    }
    body += decoder.decode();
    const data: unknown = JSON.parse(body);
    return typeof data === "object" && data !== null &&
      "authenticated" in data && data.authenticated === true &&
      "user_id" in data && typeof data.user_id === "string" &&
      /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(data.user_id);
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

function notice(status: number): string {
  return status === 429 ? "throttled" : status === 400 || status === 401 || status === 403 ? "failed" : "unavailable";
}

function appendCookies(target: Response, cookies: string[]): Response {
  for (const cookie of cookies) target.headers.append("Set-Cookie", cookie);
  return target;
}

/** Never use a browser-supplied host, return URL, token or upstream URL. */
export async function proxyAuth(
  request: Request,
  operation: string,
  env: Record<string, string | undefined>,
  send: Fetcher = fetch,
): Promise<Response> {
  if (!["login", "callback", "session", "logout"].includes(operation)) return json(404);
  const op = operation as Operation;
  const post = op === "login" || op === "logout";
  if (request.method !== (post ? "POST" : "GET")) return json(405);
  const query = new URL(request.url).search;
  const cookie = request.headers.get("cookie") ?? "";
  const locale: Locale = op === "login"
    ? (query === "?locale=en" ? "en" : "it")
    : callbackLocale(cookie);
  let config: Config;
  try {
    config = readAuthConfig(env);
  } catch {
    return json(503);
  }

  if (post && (request.headers.get("origin") !== config.origin ||
    (request.headers.has("sec-fetch-site") && request.headers.get("sec-fetch-site") !== "same-origin"))) {
    return json(403);
  }
  const redirect = op === "login" || op === "callback";
  const fail = (status: number) => {
    if (!redirect) return json(status);
    const result = account(config, locale, notice(status));
    if (op === "callback") return appendCookies(result, [
      LOGIN + "=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax",
      languageCookie(locale, true),
    ]);
    return result;
  };
  if (cookie.length > MAX_COOKIE) return fail(400);
  if (op === "login" ? !["?locale=it", "?locale=en"].includes(query)
    : op === "callback" ? query.length > MAX_QUERY + 1 : query !== "") return fail(400);

  // Retain duplicate target cookie fields so FastAPI can reject ambiguity.
  const forward = new Headers({ Accept: "application/json" });
  const credentials = [...fields(cookie, LOGIN), ...fields(cookie, SESSION)].join("; ");
  if (credentials) forward.set("Cookie", credentials);
  if (post) {
    // Preserve the actual browser Origin; never synthesize it from Host.
    forward.set("Origin", request.headers.get("origin")!);
    if (request.headers.has("sec-fetch-site")) forward.set("Sec-Fetch-Site", request.headers.get("sec-fetch-site")!);
  }
  let upstream: Response | undefined;
  try {
    const target = new URL("/auth/" + op + (op === "callback" ? query : ""), config.service);
    upstream = await send(target, {
      method: post ? "POST" : "GET",
      headers: forward,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(25000)]),
    });
    if (upstream.status === 303 && op === "login") {
      const location = upstream.headers.get("location") ?? "";
      const url = new URL(location);
      if (url.origin !== config.authorization.origin || url.pathname !== config.authorization.pathname ||
          url.username || url.password || url.hash || !url.search) return fail(503);
      const cookies = trustedCookies(upstream, { [LOGIN]: "set" });
      if (cookies.length !== 1) return fail(503);
      const headers = headersForBrowser();
      headers.set("Location", url.href);
      return appendCookies(new Response(null, { status: 303, headers }), [...cookies, languageCookie(locale)]);
    }
    if (upstream.status === 303 && op === "callback") {
      const location = upstream.headers.get("Location");
      const outcomes = ["session", "failed", "unavailable", "throttled"];
      const outcome = outcomes.find((item) => location === config.origin + "/api/auth/" + item);
      if (!outcome) return fail(503);
      const cookies = trustedCookies(upstream, outcome === "session" ? { [LOGIN]: "clear", [SESSION]: "set" } : { [LOGIN]: "clear" });
      const result = account(config, locale, outcome === "session" ? undefined : outcome);
      return appendCookies(result, [...cookies, languageCookie(locale, true)]);
    }
    if (op === "session") {
      if (upstream.status === 200) return await authenticated(upstream) ? json(200, true) : json(503);
      if (upstream.status === 401) return appendCookies(json(401), trustedCookies(upstream, { [SESSION]: "clear" }, false));
    }
    if (op === "logout" && upstream.status === 204) {
      return appendCookies(new Response(null, { status: 204, headers: headersForBrowser() }),
        [...trustedCookies(upstream, { [LOGIN]: "clear", [SESSION]: "clear" }), languageCookie(locale, true)]);
    }
    const status = [400, 401, 403, 429, 503].includes(upstream.status) ? upstream.status : 503;
    return redirect ? fail(status) : json(status, false, upstream.headers.get("Retry-After") ?? undefined);
  } catch {
    return fail(503);
  } finally {
    if (upstream?.body && !upstream.body.locked) {
      await upstream.body.cancel().catch(() => undefined);
    }
  }
}
