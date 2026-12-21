import { isUuid } from "./business-contract";

type Pair = { document_id: string; version_id: string };
type Evidence = Pair & { source_id: string; page_number: number; text: string };
export type AskInput = { question: string; language: "it" | "en"; documents: Pair[] };
export type ArchiveAnswer = {
  company_id: string; documents: Pair[]; language: "it" | "en";
  answer: string; insufficient_information: boolean; citations: Evidence[];
};

function exact(value: unknown, keys: string[]): value is Record<string, unknown> {
  return typeof value === "object" && !!value && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));
}

function text(value: unknown, limit: number): value is string {
  return typeof value === "string" && !!value.trim() &&
    Array.from(value).length <= limit && !value.includes(String.fromCharCode(0));
}

function selection(value: unknown): Pair[] | null {
  if (!Array.isArray(value) || !value.length || value.length > 2) return null;
  const rows: Pair[] = [];
  for (const pair of value) {
    if (!exact(pair, ["document_id", "version_id"]) ||
        !isUuid(pair.document_id) || !isUuid(pair.version_id) ||
        rows.some((row) => row.document_id === pair.document_id || row.version_id === pair.version_id)) return null;
    rows.push({ document_id: pair.document_id, version_id: pair.version_id });
  }
  return rows;
}

export function parseQuestion(value: unknown): AskInput | null {
  if (!exact(value, ["question", "language", "documents"]) || !text(value.question, 2000) ||
      (value.language !== "it" && value.language !== "en")) return null;
  const documents = selection(value.documents);
  return documents ? { documents, language: value.language, question: value.question } : null;
}

function matches(a: Pair, b: Pair) {
  return a.document_id === b.document_id && a.version_id === b.version_id;
}

export function parseAnswer(value: unknown, input: AskInput): ArchiveAnswer | null {
  if (!exact(value, ["company_id", "language", "documents", "answer", "citations", "insufficient_information"]) ||
      !isUuid(value.company_id) || value.language !== input.language || !text(value.answer, 16000) ||
      typeof value.insufficient_information !== "boolean" ||
      !Array.isArray(value.citations) || value.citations.length > 20 ||
      value.insufficient_information !== (value.citations.length === 0)) return null;
  const documents = selection(value.documents);
  if (!documents || documents.length !== input.documents.length ||
      documents.some((pair, i) => !matches(pair, input.documents[i]))) return null;
  const citations: Evidence[] = [];
  for (const item of value.citations) {
    if (!exact(item, ["source_id", "document_id", "version_id", "page_number", "text"]) ||
        !text(item.source_id, 128) || !text(item.text, 8000) ||
        typeof item.page_number !== "number" || !Number.isSafeInteger(item.page_number) ||
        item.page_number < 1 || item.page_number > 200) return null;
    const pair = documents.find((doc) =>
      doc.document_id === item.document_id && doc.version_id === item.version_id);
    if (!pair) return null;
    citations.push({ ...pair, source_id: item.source_id, page_number: item.page_number, text: item.text });
  }
  return { company_id: value.company_id, language: input.language, documents, answer: value.answer,
    insufficient_information: value.insufficient_information, citations };
}
