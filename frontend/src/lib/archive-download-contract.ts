import { ARCHIVE_MAX_BYTES, COMPANY_HEADER, isUuid } from "./business-contract";

export const DOCUMENT_HEADER = "X-Eporedia-Document";
export const VERSION_HEADER = "X-Eporedia-Version";

export function downloadHeaders(response: Response, document: string, version: string) {
  const headers = response.headers;
  const company = headers.get(COMPANY_HEADER);
  const length = headers.get("content-length");
  const attachment = headers.get("content-disposition");
  const prefix = 'attachment; filename="document-' + version + '.';
  if (response.status !== 200 || !isUuid(company) ||
      headers.get(DOCUMENT_HEADER) !== document || headers.get(VERSION_HEADER) !== version ||
      headers.get("content-type") !== "application/octet-stream" ||
      headers.has("content-range") || headers.has("content-encoding") ||
      headers.has("set-cookie") || headers.has("location") ||
      length === null || !/^[1-9][0-9]{0,7}$/.test(length) ||
      Number(length) > ARCHIVE_MAX_BYTES ||
      !attachment || !["pdf", "jpg", "png"].some((ext) => attachment === prefix + ext + '"')) return null;
  return { company, size: Number(length), attachment,
    filename: attachment.slice('attachment; filename="'.length, -1) };
}

/** Bound memory and never return incomplete or overlong data. */
export async function readDownload(response: Response, length: number, signal: AbortSignal): Promise<ArrayBuffer> {
  if (!Number.isInteger(length) || length < 1 || length > ARCHIVE_MAX_BYTES) throw new Error("Invalid length");
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Missing file");
  const bytes = new Uint8Array(length);
  let offset = 0;
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    for (;;) {
      signal.throwIfAborted();
      const part = await reader.read();
      signal.throwIfAborted();
      if (part.done) break;
      if (offset + part.value.length > length) throw new Error("Invalid length");
      bytes.set(part.value, offset);
      offset += part.value.length;
    }
    if (offset !== length) throw new Error("Incomplete file");
    return bytes.buffer;
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
    reader.releaseLock();
  }
}

/** Preserve a safe original name; never allow a misleading executable suffix. */
export function originalDownloadName(original: string, fallback: string): string {
  const extension = fallback.split(".").at(-1);
  if (!extension || !["pdf", "jpg", "png"].includes(extension)) return fallback;
  const valid = extension === "jpg" ? /\.jpe?g$/i : new RegExp("\\." + extension + "$", "i");
  if (!valid.test(original) || /[<>:"/\\|?*\p{Cc}\p{Cf}]/u.test(original) ||
      /^\s|^\.|\s$/.test(original) || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])\./i.test(original)) return fallback;
  return original;
}
