import { proxyArchiveDownload } from "@/lib/business-proxy";

export const runtime = "nodejs";

export async function POST(request: Request): Promise<Response> {
  return proxyArchiveDownload(request, process.env);
}
