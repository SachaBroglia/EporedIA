// Only the existing protected UI and its explicit operations are reachable.
const getRoutes = new Set([
  "/", "/it", "/en", "/favicon.ico",
  "/it/account", "/en/account", "/it/assistant", "/en/assistant",
  "/it/documents", "/en/documents", "/it/archive", "/en/archive",
  "/it/activity", "/en/activity",
  "/api/auth/callback", "/api/auth/session", "/api/health",
]);
const postRoutes = new Set([
  "/api/auth/login", "/api/auth/logout",
  "/api/business/companies", "/api/business/select",
  "/api/generate", "/api/rag/ask",
  "/api/archive/upload", "/api/archive/list", "/api/archive/download",
  "/api/archive/ask", "/api/audit/recent",
]);

export function allowedRequest(host, method, rawUrl) {
  if (host !== "localhost:3443" || typeof rawUrl !== "string") return false;
  const path = rawUrl.split("?")[0];
  if (path.includes("..") || /%2e|%2f|%5c/i.test(path) || path.includes("\\")) return false;
  if (method === "POST") return postRoutes.has(path);
  if (method !== "GET" && method !== "HEAD") return false;
  if (method === "HEAD" && path.startsWith("/api/")) return false;
  return getRoutes.has(path) || /^\/_next\/static\/[A-Za-z0-9._%/-]+$/.test(path);
}
