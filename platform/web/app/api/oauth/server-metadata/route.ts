import { authorizationServerMetadata } from "@/lib/oauth";
import { json, preflight } from "@/lib/oauthHttp";

/** RFC 8414, served at /.well-known/oauth-authorization-server. */
export function GET() {
  return json(authorizationServerMetadata(), 200, { "cache-control": "public, max-age=3600" });
}
export const OPTIONS = preflight;
