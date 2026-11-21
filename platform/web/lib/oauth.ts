/** Sign-in for the connector: Vivaran as an OAuth 2.1 authorization server for its MCP server.

    The MCP server is the protected resource at `<site>/mcp`. Claude (or any MCP client) finds this
    server through the protected-resource metadata, registers itself (dynamic client registration, or
    a client ID metadata document when its client_id is an https URL), sends the user to /oauth/authorize
    to sign in and allow it, and swaps the code for tokens at /oauth/token, always with PKCE (S256).

    Tokens are random strings; only their SHA-256 is stored. An access token lasts an hour, a refresh
    token 60 days and is replaced each time it is used. Each "Allow" is a grant: disconnecting an app
    on the dashboard revokes its grant and every token issued under it. The render server checks access
    tokens against the same tables (hosted.py, `Platform.user_for_access_token`). */

import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { lookup } from "node:dns/promises";
import { isIP } from "node:net";
import { many, one } from "./db";

export const SCOPE = "vivaran";
export const ACCESS_SECONDS = 3600;
export const REFRESH_DAYS = 60;
export const CODE_SECONDS = 600;
export const REGISTRATIONS_PER_NETWORK_PER_DAY = 30;

export function site(): string {
  return (process.env.SITE_URL ?? "http://localhost:3000").replace(/\/$/, "");
}

/** The MCP server's address: the resource every token is for. */
export function resource(): string {
  return `${site()}/mcp`;
}

export function sha256(text: string): string {
  return createHash("sha256").update(text).digest("hex");
}

function random(prefix: string): string {
  return prefix + randomBytes(32).toString("base64url");
}

export function authorizationServerMetadata() {
  const s = site();
  return {
    issuer: s,
    authorization_endpoint: `${s}/oauth/authorize`,
    token_endpoint: `${s}/oauth/token`,
    registration_endpoint: `${s}/oauth/register`,
    revocation_endpoint: `${s}/oauth/revoke`,
    scopes_supported: [SCOPE],
    response_types_supported: ["code"],
    response_modes_supported: ["query"],
    grant_types_supported: ["authorization_code", "refresh_token"],
    token_endpoint_auth_methods_supported: ["none", "client_secret_post", "client_secret_basic"],
    revocation_endpoint_auth_methods_supported: ["none", "client_secret_post", "client_secret_basic"],
    code_challenge_methods_supported: ["S256"],
    client_id_metadata_document_supported: true,
    authorization_response_iss_parameter_supported: true,
    service_documentation: `${s}/dashboard`,
  };
}

export function protectedResourceMetadata() {
  return {
    resource: resource(),
    authorization_servers: [site()],
    scopes_supported: [SCOPE],
    bearer_methods_supported: ["header"],
    resource_name: "Vivaran",
    resource_documentation: `${site()}/dashboard`,
  };
}

/** Whether `given` names this MCP server (RFC 8707). A missing resource is taken to mean it. */
export function isOurResource(given: string | null | undefined): boolean {
  if (!given) return true;
  const norm = (u: string) => u.replace(/\/+$/, "");
  return norm(given) === norm(resource()) || norm(given) === norm(site());
}

// ------------------------------------------------------------------------------------------ clients

export type Client = {
  client_id: string;
  client_secret_hash: string | null;
  name: string | null;
  uri: string | null;
  logo_uri: string | null;
  redirect_uris: string[];
  auth_method: "none" | "client_secret_post" | "client_secret_basic";
};

export class OAuthError extends Error {
  constructor(public code: string, message: string, public status = 400) {
    super(message);
  }
  body() {
    return { error: this.code, error_description: this.message };
  }
}

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

/** A redirect address a client may register: https, or http on this computer (desktop and
    command-line clients), or a private app scheme such as `cursor://`. Never a fragment. */
export function allowedRedirect(uri: string): boolean {
  let u: URL;
  try {
    u = new URL(uri);
  } catch {
    return false;
  }
  if (u.hash) return false;
  if (u.protocol === "https:") return true;
  if (u.protocol === "http:") return LOOPBACK.has(u.hostname);
  return /^[a-z][a-z0-9+.-]*\.[a-z0-9+.-]+:$/.test(u.protocol); // reverse-domain private schemes only
}

/** Whether `given` matches a registered redirect. Loopback addresses may differ in port (RFC 8252). */
export function redirectMatches(registered: string[], given: string): boolean {
  if (registered.includes(given)) return true;
  let g: URL;
  try {
    g = new URL(given);
  } catch {
    return false;
  }
  if (g.protocol !== "http:" || !LOOPBACK.has(g.hostname)) return false;
  return registered.some((r) => {
    try {
      const u = new URL(r);
      return u.protocol === "http:" && u.hostname === g.hostname && u.pathname === g.pathname && u.search === g.search;
    } catch {
      return false;
    }
  });
}

type Registration = {
  redirect_uris?: unknown;
  client_name?: unknown;
  client_uri?: unknown;
  logo_uri?: unknown;
  token_endpoint_auth_method?: unknown;
  grant_types?: unknown;
  response_types?: unknown;
  scope?: unknown;
};

function text(v: unknown, max = 200): string | null {
  return typeof v === "string" && v.trim() ? v.trim().slice(0, max) : null;
}

function httpsOrNull(v: unknown): string | null {
  const s = text(v, 500);
  if (!s) return null;
  try {
    return new URL(s).protocol === "https:" ? s : null;
  } catch {
    return null;
  }
}

function checkRegistration(r: Registration) {
  const uris = r.redirect_uris;
  if (!Array.isArray(uris) || uris.length === 0 || uris.length > 10 || !uris.every((u) => typeof u === "string")) {
    throw new OAuthError("invalid_redirect_uri", "redirect_uris must be a list of 1 to 10 addresses");
  }
  const bad = (uris as string[]).find((u) => !allowedRedirect(u));
  if (bad) throw new OAuthError("invalid_redirect_uri", `this redirect address is not allowed: ${bad}`);
  // RFC 7591 §3.2.1: the server may register different values from those asked for, and says so in its
  // answer. Clients (Claude among them) ask for more than this server offers, so keep what is supported
  // rather than refusing: a public client with PKCE, the code and refresh grants, response type code.
  const askedMethod = text(r.token_endpoint_auth_method) ?? "none";
  const method = (["none", "client_secret_post", "client_secret_basic"].includes(askedMethod) ? askedMethod : "none") as Client["auth_method"];
  const askedGrants = Array.isArray(r.grant_types) ? r.grant_types.map(String) : ["authorization_code", "refresh_token"];
  if (!askedGrants.includes("authorization_code")) {
    throw new OAuthError("invalid_client_metadata", "Vivaran signs people in with the authorization_code grant; the app must use it");
  }
  const grants = ["authorization_code", "refresh_token"];
  const askedResponses = Array.isArray(r.response_types) ? r.response_types.map(String) : ["code"];
  if (!askedResponses.includes("code")) {
    throw new OAuthError("invalid_client_metadata", "Vivaran supports response_type code only; the app must use it");
  }
  if (askedMethod !== method || askedGrants.some((g) => !grants.includes(g)) || askedResponses.some((t) => t !== "code")) {
    console.warn("oauth register: narrowed", JSON.stringify({ method: askedMethod, grants: askedGrants, responses: askedResponses }));
  }
  return { uris: uris as string[], method, grants, name: text(r.client_name, 100), uri: httpsOrNull(r.client_uri), logo: httpsOrNull(r.logo_uri) };
}

/** Dynamic client registration (RFC 7591). */
export async function register(r: Registration, network: string | null) {
  const c = checkRegistration(r);
  if (network) {
    const row = await one<{ n: number }>(
      `select count(*)::int as n from oauth_clients where network = $1 and created_at > now() - interval '24 hours'`, [network]);
    if ((row?.n ?? 0) >= REGISTRATIONS_PER_NETWORK_PER_DAY) {
      throw new OAuthError("invalid_request", "too many apps registered from this network today; try again tomorrow", 429);
    }
  }
  const clientId = random("viv_c_");
  const secret = c.method === "none" ? null : random("viv_cs_");
  await one(
    `insert into oauth_clients (client_id, client_secret_hash, name, uri, logo_uri, redirect_uris, auth_method, network)
     values ($1, $2, $3, $4, $5, $6, $7, $8) returning client_id`,
    [clientId, secret ? sha256(secret) : null, c.name, c.uri, c.logo, c.uris, c.method, network]);
  return {
    client_id: clientId,
    ...(secret ? { client_secret: secret, client_secret_expires_at: 0 } : {}),
    client_id_issued_at: Math.floor(Date.now() / 1000),
    client_name: c.name ?? undefined,
    client_uri: c.uri ?? undefined,
    logo_uri: c.logo ?? undefined,
    redirect_uris: c.uris,
    token_endpoint_auth_method: c.method,
    grant_types: c.grants,
    response_types: ["code"],
    scope: SCOPE,
  };
}

/** Whether an address is on the public internet: a metadata document is never fetched from this
    machine, a private network or a link-local address. */
async function publicHost(hostname: string): Promise<boolean> {
  const name = hostname.replace(/^\[|\]$/g, "");
  const addresses = isIP(name) ? [{ address: name }] : await lookup(name, { all: true }).catch(() => []);
  if (!addresses.length) return false;
  return addresses.every(({ address }) => {
    if (isIP(address) === 4) {
      const [a, b] = address.split(".").map(Number);
      return !(a === 10 || a === 127 || a === 0 || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31)
        || (a === 192 && b === 168) || (a === 100 && b >= 64 && b <= 127) || a >= 224);
    }
    const v6 = address.toLowerCase();
    return !(v6 === "::1" || v6 === "::" || v6.startsWith("fc") || v6.startsWith("fd") || v6.startsWith("fe80")
      || v6.startsWith("::ffff:"));
  });
}

/** A client named by the URL of its metadata document (CIMD): fetched, checked and kept for a day. */
async function metadataClient(clientId: string): Promise<Client> {
  const kept = await one<Client & { fresh: boolean }>(
    `select client_id, client_secret_hash, name, uri, logo_uri, redirect_uris, auth_method,
            fetched_at > now() - interval '1 day' as fresh
       from oauth_clients where client_id = $1`, [clientId]);
  if (kept?.fresh) return kept;
  let url: URL;
  try {
    url = new URL(clientId);
  } catch {
    throw new OAuthError("invalid_client", "client_id is not a valid address");
  }
  if (url.protocol !== "https:" || url.pathname === "/" || url.hash || !(await publicHost(url.hostname))) {
    throw new OAuthError("invalid_client", "client_id must be an https address on the public internet, with a path");
  }
  let doc: Record<string, unknown>;
  try {
    const response = await fetch(url, { redirect: "error", signal: AbortSignal.timeout(5000), headers: { accept: "application/json" } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const body = await response.text();
    if (body.length > 64_000) throw new Error("the document is too large");
    doc = JSON.parse(body);
  } catch (e) {
    if (kept) return kept; // keep working on the last good copy if the client's site is briefly down
    throw new OAuthError("invalid_client", `could not read the client's metadata document: ${(e as Error).message}`);
  }
  if (doc.client_id !== clientId) throw new OAuthError("invalid_client", "the metadata document names a different client_id");
  const c = checkRegistration(doc as Registration);
  if (c.method !== "none") throw new OAuthError("invalid_client", "a client known by its metadata document must be public (auth method none)");
  await one(
    `insert into oauth_clients (client_id, name, uri, logo_uri, redirect_uris, auth_method, metadata, fetched_at)
     values ($1, $2, $3, $4, $5, 'none', $6, now())
     on conflict (client_id) do update set name = excluded.name, uri = excluded.uri, logo_uri = excluded.logo_uri,
       redirect_uris = excluded.redirect_uris, metadata = excluded.metadata, fetched_at = now()
     returning client_id`,
    [clientId, c.name, c.uri, c.logo, c.uris, JSON.stringify(doc)]);
  return { client_id: clientId, client_secret_hash: null, name: c.name, uri: c.uri, logo_uri: c.logo, redirect_uris: c.uris, auth_method: "none" };
}

export async function findClient(clientId: string | null | undefined): Promise<Client> {
  if (!clientId) throw new OAuthError("invalid_client", "client_id is missing");
  if (clientId.startsWith("https://")) return metadataClient(clientId);
  const client = await one<Client>(
    `select client_id, client_secret_hash, name, uri, logo_uri, redirect_uris, auth_method from oauth_clients where client_id = $1`,
    [clientId]);
  if (!client) throw new OAuthError("invalid_client", "this app is not registered with Vivaran; remove the connector and add it again", 401);
  return client;
}

function sameSecret(given: string, hash: string): boolean {
  const a = Buffer.from(sha256(given), "hex");
  const b = Buffer.from(hash, "hex");
  return a.length === b.length && timingSafeEqual(a, b);
}

/** The client making a token or revocation request, authenticated the way it registered. */
export async function authenticateClient(form: URLSearchParams, authorization: string | null): Promise<Client> {
  let id = form.get("client_id");
  let secret = form.get("client_secret");
  if (authorization?.toLowerCase().startsWith("basic ")) {
    const decoded = Buffer.from(authorization.slice(6).trim(), "base64").toString();
    const colon = decoded.indexOf(":");
    if (colon > 0) {
      id = decodeURIComponent(decoded.slice(0, colon));
      secret = decodeURIComponent(decoded.slice(colon + 1));
    }
  }
  const client = await findClient(id).catch((e) => {
    throw e instanceof OAuthError ? new OAuthError("invalid_client", e.message, 401) : e;
  });
  if (client.client_secret_hash) {
    if (!secret || !sameSecret(secret, client.client_secret_hash)) throw new OAuthError("invalid_client", "wrong client secret", 401);
  }
  return client;
}

// ------------------------------------------------------------------------------------- authorizing

export type AuthorizeRequest = {
  client: Client;
  redirectUri: string;
  state: string | null;
  codeChallenge: string;
  scope: string;
  resource: string;
};

type Params = Record<string, string | undefined>;

/** Problems found before the redirect address is known are shown on the page; later ones go back to the app. */
export class ShowError extends Error {}

export class RedirectError extends Error {
  constructor(public url: string) {
    super("redirect");
  }
}

export function errorRedirect(redirectUri: string, state: string | null, code: string, description: string): string {
  const u = new URL(redirectUri);
  u.searchParams.set("error", code);
  u.searchParams.set("error_description", description);
  if (state) u.searchParams.set("state", state);
  u.searchParams.set("iss", site());
  return u.toString();
}

/** Check an authorization request the way RFC 6749 §4.1.2.1 says: the client and redirect first. */
export async function checkAuthorize(p: Params): Promise<AuthorizeRequest> {
  let client: Client;
  try {
    client = await findClient(p.client_id);
  } catch (e) {
    throw new ShowError(e instanceof OAuthError ? e.message : "this app could not be checked");
  }
  let redirectUri = p.redirect_uri;
  if (!redirectUri) {
    if (client.redirect_uris.length !== 1) throw new ShowError("the app did not say where to return to (redirect_uri)");
    redirectUri = client.redirect_uris[0];
  }
  if (!redirectMatches(client.redirect_uris, redirectUri)) {
    throw new ShowError("the app asked to return to an address it did not register");
  }
  const state = p.state ?? null;
  const fail = (code: string, why: string) => new RedirectError(errorRedirect(redirectUri!, state, code, why));
  if (p.response_type !== "code") throw fail("unsupported_response_type", "only response_type=code is supported");
  if (!p.code_challenge || !/^[A-Za-z0-9._~-]{43,128}$/.test(p.code_challenge)) {
    throw fail("invalid_request", "PKCE is required: send code_challenge");
  }
  if ((p.code_challenge_method ?? "plain") !== "S256") throw fail("invalid_request", "code_challenge_method must be S256");
  if (!isOurResource(p.resource)) throw fail("invalid_target", `this server can only give access to ${resource()}`);
  const asked = (p.scope ?? SCOPE).split(/\s+/).filter(Boolean);
  if (asked.some((s) => s !== SCOPE)) throw fail("invalid_scope", `the only scope is "${SCOPE}"`);
  return { client, redirectUri, state, codeChallenge: p.code_challenge, scope: SCOPE, resource: resource() };
}

/** The user allowed the app: a grant and a one-time code, and the address to send the browser back to. */
export async function approve(req: AuthorizeRequest, userId: string): Promise<string> {
  const grant = await one<{ id: string }>(
    `insert into oauth_grants (client_id, user_id, scope, resource) values ($1, $2::uuid, $3, $4) returning id::text`,
    [req.client.client_id, userId, req.scope, req.resource]);
  const code = random("viv_code_");
  await one(
    `insert into oauth_codes (code_hash, grant_id, redirect_uri, code_challenge, expires_at)
     values ($1, $2::bigint, $3, $4, now() + make_interval(secs => $5)) returning code_hash`,
    [sha256(code), grant!.id, req.redirectUri, req.codeChallenge, CODE_SECONDS]);
  const u = new URL(req.redirectUri);
  u.searchParams.set("code", code);
  if (req.state) u.searchParams.set("state", req.state);
  u.searchParams.set("iss", site());
  return u.toString();
}

export function deny(req: AuthorizeRequest): string {
  return errorRedirect(req.redirectUri, req.state, "access_denied", "the user did not allow access");
}

// ------------------------------------------------------------------------------------------ tokens

async function issue(grantId: string) {
  const access = random("viv_at_");
  const refresh = random("viv_rt_");
  await one(
    `insert into oauth_tokens (token_hash, kind, grant_id, expires_at)
     values ($1, 'access', $3::bigint, now() + make_interval(secs => $4)),
            ($2, 'refresh', $3::bigint, now() + make_interval(days => $5)) returning token_hash`,
    [sha256(access), sha256(refresh), grantId, ACCESS_SECONDS, REFRESH_DAYS]);
  await one(`update oauth_grants set last_used_at = now() where id = $1::bigint returning id`, [grantId]);
  if (Math.random() < 0.02) {
    // Now and then, forget codes and tokens that ended more than a day ago.
    await one(`with a as (delete from oauth_codes where expires_at < now() - interval '1 day'),
                    b as (delete from oauth_tokens where expires_at < now() - interval '1 day')
               select 1`);
  }
  return { access_token: access, token_type: "Bearer", expires_in: ACCESS_SECONDS, refresh_token: refresh, scope: SCOPE };
}

function challengeOf(verifier: string): string {
  return createHash("sha256").update(verifier).digest("base64url");
}

export async function exchangeCode(client: Client, form: URLSearchParams) {
  const code = form.get("code");
  const verifier = form.get("code_verifier");
  if (!code) throw new OAuthError("invalid_request", "code is missing");
  if (!verifier || !/^[A-Za-z0-9._~-]{43,128}$/.test(verifier)) throw new OAuthError("invalid_request", "code_verifier is missing or malformed");
  if (!isOurResource(form.get("resource"))) throw new OAuthError("invalid_target", `this server can only give access to ${resource()}`);
  // Take the code once: a second use finds nothing.
  const row = await one<{ grant_id: string; redirect_uri: string; code_challenge: string; client_id: string; live: boolean }>(
    `update oauth_codes c set used_at = now()
       from oauth_grants g
      where c.code_hash = $1 and c.used_at is null and g.id = c.grant_id and g.revoked_at is null
      returning c.grant_id::text, c.redirect_uri, c.code_challenge, g.client_id, c.expires_at > now() as live`,
    [sha256(code)]);
  if (!row || !row.live) throw new OAuthError("invalid_grant", "the code is not valid, was already used, or has expired");
  if (row.client_id !== client.client_id) throw new OAuthError("invalid_grant", "the code was issued to another app");
  const redirect = form.get("redirect_uri");
  if (redirect && redirect !== row.redirect_uri) throw new OAuthError("invalid_grant", "redirect_uri does not match the authorization request");
  if (challengeOf(verifier) !== row.code_challenge) throw new OAuthError("invalid_grant", "code_verifier does not match the code_challenge");
  return issue(row.grant_id);
}

export async function refresh(client: Client, form: URLSearchParams) {
  const token = form.get("refresh_token");
  if (!token) throw new OAuthError("invalid_request", "refresh_token is missing");
  const row = await one<{ grant_id: string; client_id: string; live: boolean }>(
    `update oauth_tokens t set used_at = now()
       from oauth_grants g
      where t.token_hash = $1 and t.kind = 'refresh' and t.used_at is null and g.id = t.grant_id and g.revoked_at is null
      returning t.grant_id::text, g.client_id, t.expires_at > now() as live`,
    [sha256(token)]);
  if (!row || !row.live) throw new OAuthError("invalid_grant", "the refresh token is not valid; connect again");
  if (row.client_id !== client.client_id) throw new OAuthError("invalid_grant", "the refresh token was issued to another app");
  return issue(row.grant_id);
}

/** RFC 7009: revoking either token ends the whole connection. Unknown tokens are not an error. */
export async function revokeToken(client: Client, token: string | null) {
  if (!token) return;
  await one(
    `update oauth_grants g set revoked_at = now()
       from oauth_tokens t
      where t.token_hash = $1 and g.id = t.grant_id and g.client_id = $2 and g.revoked_at is null
      returning g.id`,
    [sha256(token), client.client_id]);
}

// ------------------------------------------------------------------------------- the dashboard list

export type Connection = { id: string; name: string | null; redirect_host: string; created_at: Date; last_used_at: Date | null };

/** The apps connected to an account, newest use first. An app that connected more than once (each
    reconnect registers it again) is one row; its `id` lists every grant, so Disconnect ends them all. */
export async function connections(userId: string): Promise<Connection[]> {
  const rows = await many<{ id: string; name: string | null; redirect_uri: string; created_at: Date; last_used_at: Date | null }>(
    `select string_agg(g.id::text, ',' order by g.id) as id, c.name, c.redirect_uris[1] as redirect_uri,
            min(g.created_at) as created_at, max(g.last_used_at) as last_used_at
       from oauth_grants g join oauth_clients c on c.client_id = g.client_id
      where g.user_id = $1::uuid and g.revoked_at is null
        and exists (select 1 from oauth_tokens t where t.grant_id = g.id and t.kind = 'refresh' and t.used_at is null and t.expires_at > now())
      group by c.name, c.redirect_uris[1]
      order by max(coalesce(g.last_used_at, g.created_at)) desc`, [userId]);
  return rows.map(({ redirect_uri, ...r }) => ({ ...r, redirect_host: hostOf(redirect_uri) }));
}

export async function disconnect(userId: string, grantIds: string) {
  const ids = grantIds.split(",").filter((id) => /^\d+$/.test(id));
  if (!ids.length) return;
  await many(`update oauth_grants set revoked_at = now() where id = any($1::bigint[]) and user_id = $2::uuid and revoked_at is null returning id`,
    [ids, userId]);
}

export function hostOf(uri: string | undefined): string {
  try {
    return new URL(uri ?? "").host || (uri ?? "");
  } catch {
    return uri ?? "";
  }
}
