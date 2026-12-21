import { proxyArchiveAsk } from "@/lib/business-proxy";

export const runtime = "nodejs";

export async function POST(request: Request): Promise<Response> {
  return proxyArchiveAsk(request, process.env);
}
