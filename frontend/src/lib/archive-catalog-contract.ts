import { isUuid } from "./business-contract";

export const CATALOG_MAX_BODY = 4096;
export const CATALOG_MAX_RESPONSE = 256 * 1024;
export const CATALOG_PAGE_SIZE = 25;

export type CatalogCursor = { date: string | null; id: string };
export type CatalogDocument = {
  document_id: string;
  title: string;
  category: string;
  document_date: string | null;
  site_id: string | null;
  version_id: string;
  version_number: number;
  original_filename: string;
  content_type: string;
  byte_size: number;
};
export type CatalogPage = {
  company_id: string;
  documents: CatalogDocument[];
  next_cursor: CatalogCursor | null;
};

function isObject(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value: Record<string, unknown>, keys: readonly string[]): boolean {
  return Object.keys(value).length === keys.length &&
    keys.every((key) => Object.hasOwn(value, key));
}

function isDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) ||
      value.startsWith("0000-")) return false;
  const parsed = new Date(value + "T00:00:00Z");
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

function isText(value: unknown, limit: number): value is string {
  // Match Python's Unicode code-point length and reject controls/lone surrogates.
  if (typeof value !== "string" || !value.trim()) return false;
  const characters = Array.from(value);
  return characters.length <= limit && !characters.some((character) => {
    const code = character.codePointAt(0) ?? 0;
    return code < 32 || (code >= 127 && code <= 159) || (code >= 0xd800 && code <= 0xdfff);
  });
}

function positiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function parseDocument(value: unknown): CatalogDocument | null {
  if (!isObject(value) || !exactKeys(value, [
    "document_id", "title", "category", "document_date", "site_id", "version_id",
    "version_number", "original_filename", "content_type", "byte_size",
  ])) return null;
  const { document_id, title, category, document_date, site_id, version_id,
    version_number, original_filename, content_type, byte_size } = value;
  if (!isUuid(document_id) || !isUuid(version_id) ||
      !isText(title, 200) || typeof category !== "string" ||
      !/^[a-z][a-z0-9_]{0,39}$/.test(category) ||
      (document_date !== null && !isDate(document_date)) ||
      (site_id !== null && !isUuid(site_id)) ||
      !positiveInteger(version_number) || !positiveInteger(byte_size) ||
      !isText(original_filename, 255) || original_filename === "." || original_filename === ".." ||
      original_filename.includes("/") || original_filename.includes("\\") ||
      typeof content_type !== "string" || content_type.length > 127 ||
      !/^[a-z0-9][a-z0-9.+-]*\/[a-z0-9][a-z0-9.+-]*$/.test(content_type)) return null;
  return { document_id, title, category, document_date, site_id, version_id,
    version_number, original_filename, content_type, byte_size };
}

/** Strict response projection: no digest, path, key, creator or arbitrary fields. */
export function parseCatalogPage(value: unknown, site?: string): CatalogPage | null {
  if (!isObject(value) || !exactKeys(value, ["company_id", "documents", "next_cursor"]) ||
      !isUuid(value.company_id) || !Array.isArray(value.documents) || value.documents.length > 50) return null;
  const seenDocuments = new Set<string>();
  const seenVersions = new Set<string>();
  const documents: CatalogDocument[] = [];
  for (const raw of value.documents) {
    const row = parseDocument(raw);
    if (!row || (site !== undefined && row.site_id !== site) ||
        seenDocuments.has(row.document_id) || seenVersions.has(row.version_id)) return null;
    seenDocuments.add(row.document_id);
    seenVersions.add(row.version_id);
    documents.push(row);
  }
  let next_cursor: CatalogCursor | null = null;
  if (value.next_cursor !== null) {
    const cursor = value.next_cursor;
    const last = documents.at(-1);
    if (!isObject(cursor) || !exactKeys(cursor, ["date", "id"]) ||
        !last || (cursor.date !== null && !isDate(cursor.date)) || !isUuid(cursor.id) ||
        cursor.date !== last.document_date || cursor.id !== last.document_id) return null;
    next_cursor = { date: cursor.date, id: cursor.id };
  }
  return { company_id: value.company_id, documents, next_cursor };
}
