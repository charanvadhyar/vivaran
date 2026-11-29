import Link from "next/link";
import { notFound } from "next/navigation";
import { approveUpload, disconnectYouTube, grantCredits, makeApiKey, rejectUpload, revokeKey, savePlans, savePlaylists, setProUntil, syncYouTube, toggleAdmin, toggleHeld, updateMessage } from "./actions";
import { AdminNav } from "@/components/admin/AdminNav";
import { ApiKeyForm } from "@/components/admin/ApiKeyForm";
import { BarChart } from "@/components/admin/BarChart";
import { DataTable } from "@/components/admin/DataTable";
import { Funnel } from "@/components/admin/Funnel";
import { JsonForm } from "@/components/admin/JsonForm";
import { KpiGrid } from "@/components/admin/KpiGrid";
import { MessageCard } from "@/components/admin/MessageCard";
import { UploadCard } from "@/components/admin/UploadCard";
import { UserRow } from "@/components/admin/UserRow";
import { Container } from "@/components/layout/Container";
import { PageHeader } from "@/components/layout/PageHeader";
import { Section } from "@/components/layout/Section";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { isAdmin, overview, uploads, users } from "@/lib/admin";
import { apiKeys, recentShorts } from "@/lib/apiKeys";
import { counts as messageCounts, isKind, messages } from "@/lib/contact";
import { currentUser } from "@/lib/auth";
import { KIND_LABELS, getPlans } from "@/lib/credits";
import { one } from "@/lib/db";
import { connected } from "@/lib/youtube";
import styles from "./page.module.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Admin" };

const inr = (n: number) => `₹${(Math.round(n) || 0).toLocaleString("en-IN")}`; // `|| 0` turns -0 into 0
const int = (n: number) => Math.round(n).toLocaleString("en-IN");
const one1 = (n: number) => (Math.round(n * 10) / 10).toLocaleString("en-IN");
/** Credits come in quarters, so up to two decimals. */
const cr = (n: number) => ((Math.round(n * 100) / 100) || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });

export default async function Admin({ searchParams }: { searchParams: Promise<{ tab?: string; days?: string; q?: string; yt?: string; show?: string; kind?: string }> }) {
  const viewer = await currentUser();
  if (!viewer || !(await isAdmin(viewer))) notFound();
  const sp = await searchParams;
  const tab = ["overview", "users", "messages", "youtube", "api", "settings"].includes(sp.tab ?? "") ? sp.tab! : "overview";
  const days = [7, 30, 90, 365].includes(Number(sp.days)) ? Number(sp.days) : 30;

  return (
    <Container main>
      <PageHeader title="Admin" lead="How Vivaran is doing, and the tools to run it." />
      <AdminNav tab={tab} days={days} />
      {tab === "overview" ? <Overview days={days} /> : null}
      {tab === "users" ? <Users q={sp.q ?? ""} /> : null}
      {tab === "messages" ? <Messages show={sp.show === "all" ? "all" : "open"} kind={isKind(sp.kind ?? "") ? sp.kind! : null} /> : null}
      {tab === "youtube" ? <YouTube flash={sp.yt} /> : null}
      {tab === "api" ? <Api /> : null}
      {tab === "settings" ? <Settings /> : null}
    </Container>
  );
}

async function Overview({ days }: { days: number }) {
  const [o, mc] = await Promise.all([overview(days), messageCounts()]);
  const k = o.kpi;
  const margin = k.revenue_inr - k.cost_inr;
  const failRate = k.videos_done + k.videos_failed ? (k.videos_failed / (k.videos_done + k.videos_failed)) * 100 : 0;
  const per = (n: number) => (k.minutes ? n / k.minutes : 0);
  const ch = k.yt_channel;
  return (
    <>
      <Section title={`Last ${days === 365 ? "year" : `${days} days`}`} first>
        <KpiGrid items={[
          { label: "Accounts", value: int(k.users_total), sub: `${int(k.users_new)} new` },
          { label: "Active creators", value: int(k.users_rendering), sub: `rendered in the period` },
          { label: "Pro", value: int(k.pro), sub: `MRR ${inr(k.mrr_inr)}` },
          { label: "Open messages", value: int(mc?.open ?? 0), sub: mc?.grievances_late ? `${mc.grievances_late} grievances past 15 days` : `${mc?.grievances_open ?? 0} grievances open`, tone: mc?.grievances_late || mc?.unanswered ? "bad" : undefined },
          { label: "Creator program", value: int(k.creators), sub: k.held ? `${int(k.held)} sign-ups on hold` : undefined, tone: k.held ? "bad" : undefined },
          { label: "Videos made", value: int(k.videos_done), sub: `${one1(failRate)}% failed`, tone: failRate > 10 ? "bad" : undefined },
          { label: "Video minutes", value: one1(k.minutes), sub: `${one1(k.render_s_per_min)} s render per minute` },
          { label: "Estimated cost", value: inr(k.cost_inr), sub: `${inr(per(k.cost_inr))} per video minute` },
          { label: "Money received", value: inr(k.revenue_inr), sub: `margin ${inr(margin)}`, tone: k.revenue_inr > 0 ? (margin >= 0 ? "good" : "bad") : undefined },
          { label: "Credits given", value: cr(k.credits_given), sub: `${cr(k.credits_spent)} spent on renders` },
          { label: "Views on the site", value: int(k.site_views), sub: `${int(k.site_views_total)} all time · ${int(k.public_videos)} public videos` },
          { label: "On YouTube", value: int(k.yt_published), sub: `${int(k.yt_views)} views · ${int(k.yt_pending)} waiting` },
          { label: "Channel subscribers", value: ch?.subscribers != null ? int(ch.subscribers) : "–", sub: ch?.title ?? "sync on the YouTube tab" },
          { label: "Downloads", value: int(k.downloads) },
          { label: "Figures drawn", value: int(k.figures), sub: `${int(k.seo_ai)} SEO written by AI` },
        ]} />
      </Section>
      <Section title="Day by day">
        <div className={styles.charts}>
          <BarChart title="Sign-ups" data={o.series} value="signups" />
          <BarChart title="Videos made" data={o.series} value="renders" stack={{ key: "failures", label: "failed" }} />
          <BarChart title="Video minutes" data={o.series} value="minutes" format={one1} />
          <BarChart title="Estimated cost" data={o.series} value="cost" format={inr} />
          <BarChart title="Creators who rendered" data={o.series} value="active" total={int(k.users_rendering)} />
          <BarChart title="Site views" data={o.series} value="views" />
          <BarChart title="Credits spent" data={o.series} value="credits_spent" format={cr} />
          <BarChart title="Downloads" data={o.series} value="downloads" />
        </div>
      </Section>
      <Section title="Where people stop">
        <Funnel steps={[
          { label: "Signed up", value: Number(o.funnel.signed_up ?? 0) },
          { label: "Used the connector", value: Number(o.funnel.connected ?? 0) },
          { label: "Made a video", value: Number(o.funnel.rendered ?? 0) },
          { label: "Made one public", value: Number(o.funnel.published ?? 0) },
          { label: "Sent to YouTube", value: Number(o.funnel.submitted ?? 0) },
          { label: "On the channel", value: Number(o.funnel.on_youtube ?? 0) },
        ]} />
      </Section>
      <Section title="What is being made">
        <div className={styles.tables}>
          {[["By language", o.byLanguage], ["By subject", o.bySubject], ["Voiced or silent", o.byVoice]].map(([title, rows]) => (
            <DataTable key={title as string} title={title as string} columns={[{ key: "key", label: "" }, { key: "videos", label: "Videos", numeric: true }, { key: "minutes", label: "Minutes", numeric: true }]}
              rows={(rows as { key: string; videos: string; minutes: string }[]).map((r) => ({ ...r }))} />
          ))}
        </div>
      </Section>
      <Section title="Top videos and creators">
        <div className={styles.tables2}>
          <DataTable title="Most watched (site + YouTube)" columns={[{ key: "title", label: "Video" }, { key: "views", label: "Site", numeric: true }, { key: "yt", label: "YouTube", numeric: true }]}
            rows={o.topVideos.map((v) => ({ title: <Link href={`/v/${v.id}`}>{v.title}</Link>, views: int(v.views), yt: v.yt_views ? int(Number(v.yt_views)) : "–" }))} />
          <DataTable title="Creators by minutes made" columns={[{ key: "who", label: "Creator" }, { key: "videos", label: "Videos", numeric: true }, { key: "minutes", label: "Minutes", numeric: true }, { key: "views", label: "Views", numeric: true }]}
            rows={o.topCreators.map((c) => ({ who: <Link href={`/u/${c.handle}`}>{c.name}</Link>, videos: c.videos, minutes: c.minutes, views: int(Number(c.views)) }))} />
        </div>
      </Section>
      <Section title="Rewards and failures">
        <div className={styles.tables2}>
          <DataTable title="Bonus credits given" columns={[{ key: "kind", label: "For" }, { key: "times", label: "Times", numeric: true }, { key: "credits", label: "Credits", numeric: true }]}
            rows={o.rewards.map((r) => ({ kind: KIND_LABELS[r.kind] ?? r.kind, times: r.times, credits: Number(r.credits).toString() }))} />
          <DataTable title="Recent failed renders" empty="No failures in this period."
            columns={[{ key: "what", label: "Video" }, { key: "error", label: "Why" }]}
            rows={o.failures.map((f) => ({ what: <>{f.title} <small>@{f.handle}</small></>, error: <small>{f.error}</small> }))} />
        </div>
      </Section>
      <p className={styles.footnote}>Costs are estimates from the cost model on the settings tab (Gnani per 1,000 characters, server per video minute), not bills. Money received counts what you entered when granting packs and Pro.</p>
    </>
  );
}

async function Users({ q }: { q: string }) {
  const list = await users(q);
  return (
    <Section title={`${list.length} ${list.length === 1 ? "account" : "accounts"}${q ? ` matching “${q}”` : ""}`} first>
      <form className={styles.search}>
        <input type="hidden" name="tab" value="users" />
        <input name="q" defaultValue={q} placeholder="Name, handle or email" aria-label="Search accounts" />
        <Button type="submit" size="sm">Search</Button>
      </form>
      <div className={styles.list}>
        {list.map((u) => <UserRow key={u.id} u={u} grant={grantCredits} setPro={setProUntil} toggleAdmin={toggleAdmin} toggleHeld={toggleHeld} />)}
      </div>
      <p className={styles.footnote}>Until online payment is set up: when someone pays you, give the credits with “Pack bought” or set Pro, and enter the amount received so it shows in the analytics.</p>
    </Section>
  );
}

async function Messages({ show, kind }: { show: "open" | "all"; kind: string | null }) {
  const [list, c] = await Promise.all([messages(show, kind as "sales" | null), messageCounts()]);
  const link = (s: string, k: string | null) => `/admin?tab=messages&show=${s}${k ? `&kind=${k}` : ""}`;
  return (
    <Section title={show === "open" ? `Open messages (${list.length})` : "All messages"} first>
      <p className={styles.muted}>
        {c?.grievances_open ?? 0} open grievance{c?.grievances_open === 1 ? "" : "s"}{c?.grievances_late ? `, ${c.grievances_late} past 15 days` : ""}
        {c?.unanswered ? ` · ${c.unanswered} not acknowledged within 24 hours` : ""}. Reply by email, then set the status:
        acknowledged once you have replied, resolved when it is dealt with.
      </p>
      <p className={styles.muted}>
        <Link href={link("open", null)}>Open</Link> · <Link href={link("all", null)}>All</Link> ·{" "}
        {["sales", "grievance", "support", "other"].map((k, i) => <span key={k}>{i ? " · " : ""}<Link href={link(show, k)}>{k}</Link></span>)}
      </p>
      {list.length ? <div className={styles.list}>{list.map((m) => <MessageCard key={m.id} m={m} update={updateMessage} />)}</div> : <p className={styles.muted}>Nothing here.</p>}
    </Section>
  );
}

async function YouTube({ flash }: { flash?: string }) {
  const [isConnected, pending, recent, channel, syncError] = await Promise.all([
    connected(), uploads(["pending", "approved", "uploading", "failed"]), uploads(["published", "rejected"]),
    one<{ value: { title?: string; subscribers?: number; views?: number; videos?: number }; updated_at: Date }>(`select value, updated_at from settings where key = 'youtube_channel'`),
    one<{ value: string }>(`select value from settings where key = 'youtube_sync_error' and updated_at > now() - interval '1 hour'`),
  ]);
  return (
    <>
      <Section title="The channel" first>
        {flash ? <Alert tone={flash === "connected" ? "info" : "danger"}>{flash === "connected" ? "The channel is connected." : `Could not connect: ${flash}`}</Alert> : null}
        <div className={styles.channel}>
          {isConnected ? (
            <>
              <div>
                <strong>{channel?.value.title ?? "Connected"}</strong>
                {channel ? <p className={styles.muted}>{int(channel.value.subscribers ?? 0)} subscribers · {int(channel.value.views ?? 0)} views · {int(channel.value.videos ?? 0)} videos · as of {new Date(channel.updated_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" })}</p> : <p className={styles.muted}>Sync to see its numbers.</p>}
                {syncError ? <p className={styles.error}>{syncError.value}</p> : null}
              </div>
              <div className={styles.row}>
                <form action={syncYouTube}><Button type="submit">Sync views and give milestone credits</Button></form>
                <form action={disconnectYouTube}><Button type="submit" variant="ghost">Disconnect</Button></form>
              </div>
            </>
          ) : (
            <>
              <p className={styles.muted}>Connect the Vivaran channel once, signed in as its owner. Uploads and view counts use this.</p>
              <Button href="/api/admin/youtube/connect" variant="primary">Connect the YouTube channel</Button>
            </>
          )}
        </div>
      </Section>
      <Section title={`Waiting (${pending.length})`}>
        {pending.length ? <div className={styles.uploads}>{pending.map((u) => <UploadCard key={u.id} u={u} approve={approveUpload} reject={rejectUpload} />)}</div>
          : <p className={styles.muted}>Nothing to review.</p>}
      </Section>
      <Section title="Done">
        {recent.length ? <div className={styles.uploads}>{recent.map((u) => <UploadCard key={u.id} u={u} approve={approveUpload} reject={rejectUpload} />)}</div>
          : <p className={styles.muted}>No videos on the channel yet.</p>}
      </Section>
    </>
  );
}

const when = (d: Date | null) => (d ? new Date(d).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" }) : "never");

/** Keys for the Shorts API, and the Shorts made through it. */
async function Api() {
  const [keys, recent] = await Promise.all([apiKeys(), recentShorts()]);
  const site = (process.env.SITE_URL ?? "").replace(/\/$/, "");
  return (
    <>
      <Section title="Make a key" first>
        <p className={styles.muted}>A partner site (Medhas) sends postings to <code>{site}/api/v1/videos</code> with
          <code> Authorization: Bearer &lt;key&gt;</code> and gets back vertical Shorts. Keys with the same name share their videos,
          so a key can be replaced without losing them: make the new one, switch the partner over, then revoke the old one.</p>
        <ApiKeyForm make={makeApiKey} />
      </Section>
      <Section title="Keys">
        <DataTable title="Every key, newest first" empty="No keys yet."
          columns={[{ key: "who", label: "For" }, { key: "key", label: "Key" }, { key: "hook", label: "Webhook" },
            { key: "made", label: "Made", numeric: true }, { key: "today", label: "Today", numeric: true }, { key: "used", label: "Last used" }, { key: "act", label: "" }]}
          rows={keys.map((k) => ({
            who: k.name, key: <code>{k.key_prefix}…</code>, hook: k.webhook_url ? <small>{k.webhook_url}</small> : "–",
            made: `${k.made}${Number(k.failed) ? ` (${k.failed} failed)` : ""}`, today: `${k.today} / ${k.daily_limit}`, used: when(k.last_used_at),
            act: k.revoked_at ? <small>revoked {when(k.revoked_at)}</small> : (
              <form action={revokeKey}><input type="hidden" name="id" value={k.id} /><Button type="submit" size="sm" variant="ghost">Revoke</Button></form>
            ),
          }))} />
      </Section>
      <Section title="Recent Shorts">
        <DataTable title="The last 30" empty="No Shorts yet."
          columns={[{ key: "what", label: "Posting" }, { key: "state", label: "State" }, { key: "len", label: "Length", numeric: true }, { key: "hook", label: "Webhook" }, { key: "at", label: "Asked" }]}
          rows={recent.map((v) => ({
            what: <>{v.state === "done" ? <a href={`${site}/media/shorts/${v.media_token}.mp4`} target="_blank" rel="noreferrer">{v.title ?? v.posting_id}</a> : v.title ?? v.posting_id} <small>{v.name} · {v.posting_id}</small></>,
            state: v.error ? <span title={v.error}>{v.state}: <small>{v.error}</small></span> : v.state,
            len: v.seconds ? `${Math.round(v.seconds)} s` : "–", hook: v.webhook_state ?? "–", at: when(v.created_at),
          }))} />
      </Section>
    </>
  );
}

async function Settings() {
  const plans = await getPlans();
  const playlists = await one<{ value: Record<string, string> }>(`select value from settings where key = 'youtube_playlists'`);
  return (
    <>
      <Section title="Plans, prices and rewards" first>
        <JsonForm name="plans" label="Plans" save={savePlans} initial={JSON.stringify(plans, null, 2)}
          help="Credits each month per tier, the longest video, the watermark, figure allowance, what a video costs, the rewards, the packs, downloads per day, the YouTube channel link (shown for the subscribe reward) and the cost model the analytics use. Changes apply at once." />
      </Section>
      <Section title="YouTube playlists">
        <JsonForm name="playlists" label="Playlist for each subject" save={savePlaylists}
          initial={JSON.stringify(playlists?.value ?? { dsa: "", coa: "", os: "", dbms: "", ml: "", networks: "", maths: "", other: "" }, null, 2)}
          help="The playlist id (from the playlist's link, after list=) that each subject's videos are added to. Leave one empty to skip it." />
      </Section>
    </>
  );
}
