import { fetchBackend } from "@/lib/backend";

export async function GET() {
  const headers = {
    "Cache-Control": "no-store",
  };

  try {
    const response = await fetchBackend("/health");

    if (!response.ok) {
      return Response.json(
        { status: "unavailable" },
        { status: 502, headers },
      );
    }

    const data: unknown = await response.json();

    if (
      typeof data !== "object" ||
      data === null ||
      !("status" in data) ||
      data.status !== "ok" ||
      !("service" in data) ||
      typeof data.service !== "string" ||
      !("version" in data) ||
      typeof data.version !== "string"
    ) {
      return Response.json(
        { status: "unavailable" },
        { status: 502, headers },
      );
    }

    return Response.json(
      {
        status: data.status,
        service: data.service,
        version: data.version,
      },
      { headers },
    );
  } catch {
    return Response.json(
      { status: "unavailable" },
      { status: 503, headers },
    );
  }
}