/** Keys for the Shorts API (POST /api/v1/videos), made and revoked on the admin page.
    Only a SHA-256 hash of each key is kept; the webhook secret is kept encrypted with
    pgcrypto and CEVG_KEY_SECRET, because the render server needs it to sign webhooks. */
import { createHash, randomBytes } from "node:crypto";
import { many, one } from "./db";

export type ApiKey = {
  id: string; name: string; key_prefix: string; webhook_url: string | null; daily_limit: number;
  created_at: Date; last_used_at: Date | null; revoked_at: Date | null;
  made: string; failed: string; today: string;
};

export type ShortRow = {
  id: string; name: string; posting_id: string; title: string | null; state: string; error: string | null;
  seconds: number | null; media_token: string; webhook_state: string | null; created_at: Date;
};

export async function apiKeys(): Promise<ApiKey[]> {
  return many<ApiKey>(`
    select k.id, k.name, k.key_prefix, k.webhook_url, k.daily_limit, k.created_at, k.last_used_at, k.revoked_at,
           count(v.id) filter (where v.state = 'done') as made,
           count(v.id) filter (where v.state = 'failed') as failed,
           count(v.id) filter (where v.created_at > now() - interval '1 day') as today
      from api_keys k left join short_videos v on v.key_id = k.id
     group by k.id order by k.revoked_at nulls first, k.created_at desc`);
}

export async function recentShorts(): Promise<ShortRow[]> {
  return many<ShortRow>(`
    select v.id, k.name, v.posting_id, v.title, v.state, v.error, v.seconds, v.media_token, v.webhook_state, v.created_at
      from short_videos v join api_keys k on k.id = v.key_id order by v.created_at desc limit 30`);
}

/** Check a webhook address: https only (http is accepted for localhost while developing). */
export function checkWebhook(raw: string): string | null {
  if (!raw) return null;
  let url: URL;
  try { url = new URL(raw); } catch { throw new Error("The webhook address is not a valid link."); }
  const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  if (url.protocol !== "https:" && !(local && url.protocol === "http:")) throw new Error("The webhook address must start with https://.");
  return url.toString();
}

/** Make a key. Returns the key and the webhook secret: they are shown once and never again. */
export async function createApiKey(adminId: string, name: string, webhookUrl: string | null, dailyLimit: number) {
  const secret = process.env.CEVG_KEY_SECRET;
  if (!secret) throw new Error("CEVG_KEY_SECRET is not set");
  const key = `viv_live_${randomBytes(24).toString("base64url")}`;
  const webhookSecret = webhookUrl ? `whsec_${randomBytes(24).toString("base64url")}` : null;
  await one(
    `insert into api_keys (name, key_hash, key_prefix, webhook_url, webhook_secret_enc, daily_limit, created_by)
     values ($1, $2, $3, $4, case when $5::text is null then null else pgp_sym_encrypt($5::text, $6) end, $7, $8) returning id`,
    [name, createHash("sha256").update(key).digest("hex"), key.slice(0, 13), webhookUrl, webhookSecret, secret, dailyLimit, adminId]);
  return { key, webhookSecret };
}

export async function revokeApiKey(id: string) {
  await one(`update api_keys set revoked_at = now() where id = $1::bigint and revoked_at is null returning id`, [id]);
}
