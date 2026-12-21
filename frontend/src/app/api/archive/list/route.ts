import { proxyArchiveList } from "@/lib/business-proxy";

export const runtime = "nodejs";

export async function POST(request: Request): Promise<Response> {
  return proxyArchiveList(request, process.env);
}
