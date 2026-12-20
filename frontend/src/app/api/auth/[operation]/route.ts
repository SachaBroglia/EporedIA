import { proxyAuth } from "@/lib/auth-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type Context = { params: Promise<{ operation: string }> };

async function handle(request: Request, context: Context) {
  const { operation } = await context.params;
  return proxyAuth(request, operation, process.env);
}

export const GET = handle;
export const POST = handle;
