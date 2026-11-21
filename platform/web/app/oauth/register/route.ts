import { clientIp, networkOf } from "@/lib/credits";
import { OAuthError, register } from "@/lib/oauth";
import { json, oauthError, preflight } from "@/lib/oauthHttp";

/** Dynamic client registration (RFC 7591): how Claude and other MCP clients introduce themselves. */
export async function POST(request: Request) {
  try {
    const body = await request.json().catch(() => {
      throw new OAuthError("invalid_client_metadata", "the body must be JSON");
    });
    const network = networkOf(clientIp((name) => request.headers.get(name)));
    return json(await register(body ?? {}, network), 201);
  } catch (e) {
    return oauthError(e);
  }
}
export const OPTIONS = preflight;
