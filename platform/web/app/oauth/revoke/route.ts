import { authenticateClient, revokeToken } from "@/lib/oauth";
import { formOf, json, oauthError, preflight } from "@/lib/oauthHttp";

/** RFC 7009: an app signing out. Always 200, even for a token we do not know. */
export async function POST(request: Request) {
  try {
    const form = await formOf(request);
    const client = await authenticateClient(form, request.headers.get("authorization"));
    await revokeToken(client, form.get("token"));
    return json({});
  } catch (e) {
    return oauthError(e);
  }
}
export const OPTIONS = preflight;
