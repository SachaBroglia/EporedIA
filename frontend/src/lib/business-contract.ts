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
};

export function parseCompanies(value: unknown): CompanyChoice[] | null {
  if (!value || typeof value !== "object" || !("companies" in value) ||
      !Array.isArray(value.companies)) return null;
  const result: CompanyChoice[] = [];
  const ids = new Set<string>();
  for (const raw of value.companies as unknown[]) {
    if (!raw || typeof raw !== "object") return null;
    const { id, name, context, selected } = raw as Record<string, unknown>;
    if (!isUuid(id) || ids.has(id) || typeof name !== "string" ||
        !name.trim() || name.length > 200 || !isUuid(context) ||
        typeof selected !== "boolean" ||
        (result.length && context !== result[0].context)) return null;
    ids.add(id);
    result.push({ id, name, context, selected });
  }
  return result.filter((item) => item.selected).length <= 1 ? result : null;
}

export function parseContext(value: unknown): string | null {
  return value && typeof value === "object" && "context" in value &&
    isUuid(value.context) ? value.context : null;
}
