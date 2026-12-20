import { isLocale } from "@/i18n";
import { prepareBusiness } from "@/lib/business-proxy";

function errorResponse(error: string, status: number) {
  return Response.json(
    { error },
    {
      status,
      headers: { "Cache-Control": "no-store" },
    },
  );
}

export async function POST(request: Request) {
  const prepared = await prepareBusiness(request, "/generate", process.env);
  if (prepared instanceof Response) return prepared;
  let body: unknown;

  try {
    body = await request.json();
  } catch {
    return errorResponse("INVALID_JSON", 400);
  }

  if (
    typeof body !== "object" ||
    body === null ||
    !("prompt" in body) ||
    typeof body.prompt !== "string" ||
    !body.prompt.trim() ||
    body.prompt.length > 2000 ||
    !("language" in body) ||
    typeof body.language !== "string" ||
    !isLocale(body.language)
  ) {
    return errorResponse("INVALID_REQUEST", 422);
  }

  try {
    const response = await prepared.send(
      JSON.stringify({ prompt: body.prompt.trim(), language: body.language }),
      135000,
    );

    if (!response.ok) {
      if ([401, 403, 429].includes(response.status)) {
        return errorResponse("BUSINESS_ACCESS_DENIED", response.status);
      }
      return errorResponse("AI_GENERATION_FAILED", 502);
    }

    const data: unknown = await response.json();

    if (
      typeof data !== "object" ||
      data === null ||
      !("answer" in data) ||
      typeof data.answer !== "string" ||
      !data.answer.trim()
    ) {
      return errorResponse("INVALID_AI_RESPONSE", 502);
    }

    return Response.json(
      { answer: data.answer },
      {
        headers: { "Cache-Control": "no-store" },
      },
    );
  } catch (error) {
    if (
      error instanceof DOMException &&
      error.name === "TimeoutError"
    ) {
      return errorResponse("REQUEST_TIMEOUT", 504);
    }

    return errorResponse("BACKEND_UNAVAILABLE", 503);
  }
}