export const CONTEXT_HEADER = "X-Eporedia-Context";
export const COMPANY_HEADER = "X-Eporedia-Company";
export const SESSION_COOKIE = "__Host-eporedia-session";
export const PROTECTED_HEADER = "X-Eporedia-Protected";

export function isUuid(value: unknown): value is string {
  return typeof value === "string" &&
    /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(value);
}

export type CompanyChoice = {
  id: string;
  name: string;
  context: string;
  selected: boolean;
  permissions: string[];
};

export function parseCompanies(value: unknown): CompanyChoice[] | null {
  if (!value || typeof value !== "object" || !("companies" in value) ||
      !Array.isArray(value.companies)) return null;
  const result: CompanyChoice[] = [];
  const ids = new Set<string>();
  for (const raw of value.companies as unknown[]) {
    if (!raw || typeof raw !== "object") return null;
    const { id, name, context, selected, permissions } = raw as Record<string, unknown>;
    if (!isUuid(id) || ids.has(id) || typeof name !== "string" ||
        !name.trim() || name.length > 200 || !isUuid(context) ||
        typeof selected !== "boolean" ||
        !Array.isArray(permissions) ||
        permissions.some((code: unknown) => typeof code !== "string" ||
          code.length > 80 || !/^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$/.test(code)) ||
        new Set(permissions).size !== permissions.length ||
        (!selected && permissions.length !== 0) ||
        (result.length && context !== result[0].context)) return null;
    ids.add(id);
    result.push({ id, name, context, selected, permissions: [...permissions] });
  }
  return result.filter((item) => item.selected).length <= 1 ? result : null;
}

export function parseContext(value: unknown): string | null {
  return value && typeof value === "object" && "context" in value &&
    isUuid(value.context) ? value.context : null;
}


export type BusinessModule = "assistant" | "documents" | "archive" | "archiveUpload" | "archiveDownload" | "archiveAsk" | "activity";

const requirements: Record<BusinessModule, readonly string[]> = {
  activity: ["audit.read"],
  assistant: ["assistant.generate"],
  documents: ["documents.upload", "documents.read", "documents.ask"],
  archive: ["archive.read"],
  archiveUpload: ["archive.read", "archive.upload"],
  archiveAsk: ["archive.read", "archive.download", "archive.ask", "documents.ask"],
  archiveDownload: ["archive.read", "archive.download"],
};

export function allowedModule(permissions: readonly string[], module: BusinessModule): boolean {
  return requirements[module].every((permission) => permissions.includes(permission));
}

export const ARCHIVE_MAX_BYTES = 10 * 1024 * 1024;
export const ARCHIVE_MAX_ENVELOPE = 4 * Math.ceil(ARCHIVE_MAX_BYTES / 3) + 16384;
export const ARCHIVE_REQUEST_HEADER = "X-Eporedia-Request";
export const ARCHIVE_SITE_HEADER = "X-Eporedia-Site";

export type ArchiveReceipt = {
  document_id: string;
  version_id: string;
  company_id: string;
  request_id: string;
  byte_size: number;
  state: "ready";
};

export function parseArchiveReceipt(value: unknown, requestId: string): ArchiveReceipt | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const { document_id, version_id, company_id, request_id, byte_size, state } =
    value as Record<string, unknown>;
  if (Object.keys(value).length !== 6 ||
      !isUuid(document_id) || !isUuid(version_id) || !isUuid(company_id) ||
      !isUuid(request_id) || request_id !== requestId || state !== "ready" ||
      typeof byte_size !== "number" || !Number.isInteger(byte_size) ||
      byte_size < 1 || byte_size > ARCHIVE_MAX_BYTES) return null;
  return { document_id, version_id, company_id, request_id, byte_size, state };
}
