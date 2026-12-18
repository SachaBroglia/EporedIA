import "server-only";

type BackendPath =
  | "/health"
  | "/generate"
  | "/documents/upload"
  | "/rag/ask";

export async function fetchBackend(
  path: BackendPath,
  options: RequestInit = {},
  timeoutMs = 5000,
): Promise<Response> {
  const backendUrl =
    process.env.EPOREDIA_BACKEND_URL ??
    "http://127.0.0.1:8000";

  const timeoutSignal = AbortSignal.timeout(timeoutMs);

  const signal = options.signal
    ? AbortSignal.any([options.signal, timeoutSignal])
    : timeoutSignal;

  return fetch(new URL(path, backendUrl), {
    ...options,
    cache: "no-store",
    redirect: "error",
    signal,
  });
}