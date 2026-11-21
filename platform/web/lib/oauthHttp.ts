import { NextResponse } from "next/server";
import { OAuthError } from "./oauth";

/** OAuth endpoints answer browsers too (MCP Inspector, web clients): open CORS, never cached. */
export const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "authorization, content-type, mcp-protocol-version",
  "access-control-max-age": "86400",
};

export function json(body: unknown, status = 200, extra: Record<string, string> = {}) {
  return NextResponse.json(body, { status, headers: { ...CORS, "cache-control": "no-store", pragma: "no-cache", ...extra } });
}

export function preflight() {
  return new NextResponse(null, { status: 204, headers: CORS });
}

export function oauthError(e: unknown) {
  if (e instanceof OAuthError) {
    const extra: Record<string, string> = e.status === 401 ? { "www-authenticate": 'Basic realm="vivaran"' } : {};
    return json(e.body(), e.status, extra);
  }
  console.error("oauth:", e);
  return json({ error: "server_error", error_description: "something went wrong on Vivaran's side" }, 500);
}

/** A token or revocation request body: form-encoded, as RFC 6749 says (JSON is accepted too). */
export async function formOf(request: Request): Promise<URLSearchParams> {
  const type = request.headers.get("content-type") ?? "";
  if (type.includes("application/json")) {
    const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
    return new URLSearchParams(Object.entries(body).map(([k, v]) => [k, String(v)]));
  }
  return new URLSearchParams(await request.text());
}
