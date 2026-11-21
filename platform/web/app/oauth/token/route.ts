import { authenticateClient, exchangeCode, OAuthError, refresh } from "@/lib/oauth";
import { formOf, json, oauthError, preflight } from "@/lib/oauthHttp";

/** The token endpoint: a code (with its PKCE verifier) or a refresh token, for a new pair of tokens. */
export async function POST(request: Request) {
  try {
    const form = await formOf(request);
    const client = await authenticateClient(form, request.headers.get("authorization"));
    const grant = form.get("grant_type");
    if (grant === "authorization_code") return json(await exchangeCode(client, form));
    if (grant === "refresh_token") return json(await refresh(client, form));
    throw new OAuthError("unsupported_grant_type", "grant_type must be authorization_code or refresh_token");
  } catch (e) {
    return oauthError(e);
  }
}
export const OPTIONS = preflight;
