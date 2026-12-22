import { isUuid } from "./business-contract";

export const actions = [
  "company.select", "audit.read", "archive.ready", "archive.list",
  "archive.download", "archive.ask", "archive.upload", "archive.read_check",
  "archive.upload_check", "assistant.generate", "documents.upload", "documents.ask",
  "assistant.check", "documents.upload_check", "documents.ask_check",
] as const;

export type ActivityAction = typeof actions[number];
export type ActivityEvent = {
  id: string;
  occurred_at: string;
  company_id: string;
  user_id: string;
  site_id: string | null;
  resource_id: string;
  action: ActivityAction;
  outcome: "success" | "denied";
};

export function parseActivity(value: unknown, context: string, company?: string): ActivityEvent[] | null {
  if (!value || typeof value !== "object" || Object.keys(value).length !== 2 ||
      !("context" in value) || value.context !== context || !isUuid(context) ||
      !("events" in value) || !Array.isArray(value.events) || value.events.length > 50) return null;
  const result: ActivityEvent[] = [];
  const seen = new Set<string>();
  for (const raw of value.events as unknown[]) {
    if (!raw || typeof raw !== "object" || Object.keys(raw).length !== 8) return null;
    const { id, occurred_at, company_id, user_id, site_id, resource_id, action, outcome } =
      raw as Record<string, unknown>;
    if (!isUuid(id) || seen.has(id) || !isUuid(company_id) ||
        (company !== undefined && company_id !== company) ||
        (result.length && company_id !== result[0].company_id) ||
        !isUuid(user_id) || !isUuid(resource_id) || (site_id !== null && !isUuid(site_id)) ||
        typeof action !== "string" || !actions.some((name) => name === action) ||
        (outcome !== "success" && outcome !== "denied") ||
        typeof occurred_at !== "string" ||
        !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(occurred_at) ||
        !Number.isFinite(Date.parse(occurred_at))) return null;
    if (outcome === "denied" && (site_id !== null || resource_id !== company_id || action === "archive.ready")) return null;
    if (outcome === "success" && (action.endsWith("check") || action === "archive.upload")) return null;
    if (!action.startsWith("archive.") && (site_id !== null || resource_id !== company_id)) return null;
    if (action === "archive.list" && resource_id !== company_id) return null;
    seen.add(id);
    result.push({ id, occurred_at, company_id, user_id, site_id, resource_id,
      action: action as ActivityAction, outcome });
  }
  return result;
}
