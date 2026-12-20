import { isLocale } from "@/i18n";
import { prepareBusiness } from "@/lib/business-proxy";

const MIB = 1024 * 1024;
const MAX_FILES = 10;
const MAX_FILE_SIZE = 10 * MIB;
const MAX_TOTAL_SIZE = 25 * MIB;
// Reserve 1 MiB for multipart boundaries, file names and text fields.
const MAX_BODY_SIZE = MAX_TOTAL_SIZE + MIB;
const TIMEOUT_MS = 300_000;

const headers = { "Cache-Control": "no-store" };

function fail(error: string, status: number) {
  return Response.json({ error }, { status, headers });
}

function isCitation(value: unknown) {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;

  return (
    typeof item.source_id === "string" &&
    typeof item.document_id === "string" &&
    typeof item.filename === "string" &&
    Number.isInteger(item.page_number) &&
    Number.isInteger(item.chunk_index) &&
    Number.isFinite(item.score) &&
    typeof item.text === "string"
  );
}

export async function POST(request: Request) {
  const prepared = await prepareBusiness(request, "/rag/ask", process.env);
  if (prepared instanceof Response) return prepared;
  const type = request.headers.get("content-type") ?? "";
  if (!/^multipart\/form-data\s*;/i.test(type)) {
    return fail("INVALID_CONTENT_TYPE", 415);
  }
  if (!request.body) return fail("INVALID_FORM", 400);

  // Limit the incoming body even if the request has no Content-Length.
  let bytes = 0;
  const limitedBody = request.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        bytes += chunk.byteLength;
        if (bytes > MAX_BODY_SIZE) {
          throw new Error("UPLOAD_TOO_LARGE");
        }
        controller.enqueue(chunk);
      },
    }),
  );

  let form: FormData;
  try {
    form = await new Response(limitedBody, {
      headers: { "Content-Type": type },
    }).formData();
  } catch {
    return bytes > MAX_BODY_SIZE
      ? fail("UPLOAD_TOO_LARGE", 413)
      : fail("INVALID_FORM", 400);
  }

  const question = form.get("question");
  const language = form.get("language") ?? "it";
  const files = form.getAll("files");

  if (
    typeof question !== "string" ||
    !question.trim() ||
    question.length > 2000 ||
    typeof language !== "string" ||
    !isLocale(language)
  ) {
    return fail("INVALID_REQUEST", 422);
  }

  if (!files.length) return fail("MISSING_FILES", 422);
  if (files.length > MAX_FILES) return fail("TOO_MANY_FILES", 413);

  // Forward only the fields expected by FastAPI.
  const body = new FormData();
  body.set("question", question.trim());
  body.set("language", language);

  let total = 0;
  for (const file of files) {
    if (typeof file === "string" || !file.size) {
      return fail("INVALID_FILE", 422);
    }
    // FastAPI checks the actual content during document extraction.
    if (!/\.(pdf|jpe?g|png)$/i.test(file.name)) {
      return fail("UNSUPPORTED_FORMAT", 415);
    }

    total += file.size;
    if (file.size > MAX_FILE_SIZE || total > MAX_TOTAL_SIZE) {
      return fail("UPLOAD_TOO_LARGE", 413);
    }
    body.append("files", file);
  }

  try {
    // Let fetch generate the multipart boundary for the new form.
    const response = await prepared.send(body, TIMEOUT_MS);

    if (!response.ok) {
      switch (response.status) {
        case 401:
        case 403:
        case 429:
          return fail("BUSINESS_ACCESS_DENIED", response.status);
        case 413:
          return fail("UPLOAD_TOO_LARGE", 413);
        case 415:
          return fail("UNSUPPORTED_FORMAT", 415);
        case 422:
          return fail("INVALID_DOCUMENT", 422);
        case 503:
          return fail("OCR_UNAVAILABLE", 503);
        case 504:
          return fail("REQUEST_TIMEOUT", 504);
        default:
          return fail("RAG_FAILED", 502);
      }
    }

    const data = await response.json();
    if (
      typeof data?.answer !== "string" ||
      !data.answer.trim() ||
      !Array.isArray(data.citations) ||
      !data.citations.every(isCitation) ||
      typeof data.insufficient_information !== "boolean" ||
      data.language !== language
    ) {
      return fail("INVALID_RAG_RESPONSE", 502);
    }

    return Response.json(data, { headers });
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      return fail("REQUEST_TIMEOUT", 504);
    }
    if (error instanceof SyntaxError) {
      return fail("INVALID_RAG_RESPONSE", 502);
    }
    return fail("BACKEND_UNAVAILABLE", 503);
  }
}
