import { proxyCompanies } from "@/lib/business-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: Request, { params }: { params: Promise<{ operation: string }> }) {
  const { operation } = await params;
  return proxyCompanies(request, operation, process.env);
}
