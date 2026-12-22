import { proxyActivity } from "@/lib/business-proxy";

export const runtime = "nodejs";

export function POST(request: Request): Promise<Response> {
  return proxyActivity(request, process.env);
}
