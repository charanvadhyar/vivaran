import { protectedResourceMetadata } from "@/lib/oauth";
import { json, preflight } from "@/lib/oauthHttp";

/** RFC 9728, served at /.well-known/oauth-protected-resource[/mcp]: where to sign in for the MCP server. */
export function GET() {
  return json(protectedResourceMetadata(), 200, { "cache-control": "public, max-age=3600" });
}
export const OPTIONS = preflight;
