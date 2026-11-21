import { redirect } from "next/navigation";
import { decide, switchAccount } from "./actions";
import { Container } from "@/components/layout/Container";
import { Alert } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { currentUser } from "@/lib/auth";
import { BRAND } from "@/lib/brand";
import { checkAuthorize, hostOf, RedirectError, ShowError } from "@/lib/oauth";
import styles from "./page.module.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Connect", robots: { index: false } };

type Search = Record<string, string | string[] | undefined>;

function flat(search: Search): Record<string, string> {
  return Object.fromEntries(Object.entries(search).flatMap(([k, v]) => (typeof v === "string" ? [[k, v]] : [])));
}

/** The Allow page an MCP client sends the user to: sign in, see which app is asking, allow or cancel. */
export default async function Authorize({ searchParams }: { searchParams: Promise<Search> }) {
  const params = flat(await searchParams);
  const query = new URLSearchParams(params).toString();
  const user = await currentUser();
  if (!user) redirect(`/login?next=${encodeURIComponent(`/oauth/authorize?${query}`)}`);

  let request;
  try {
    request = await checkAuthorize(params);
  } catch (e) {
    if (e instanceof RedirectError) redirect(e.url);
    const why = e instanceof ShowError ? e.message : "something went wrong on Vivaran's side";
    if (!(e instanceof ShowError)) console.error("authorize:", e);
    return (
      <Container main narrow>
        <Card className={styles.card} title="This connection cannot go ahead">
          <Alert tone="danger">{why}.</Alert>
          <p className={styles.small}>Go back to your assistant, remove the Vivaran connector and add it again.</p>
        </Card>
      </Container>
    );
  }

  const appName = request.client.name ?? "An app";
  const returnsTo = hostOf(request.redirectUri);
  return (
    <Container main narrow>
      <Card className={styles.card}>
        <div className={styles.head}>
          <span className={styles.mark} aria-hidden />
          <h1>Connect {appName} to {BRAND.name}</h1>
        </div>
        <p className={styles.lead}>
          <strong>{appName}</strong> wants to use your {BRAND.name} account. After you allow it, you go back to{" "}
          <span className={styles.host}>{returnsTo}</span>.
        </p>

        <div className={styles.who}>
          <Avatar name={user.name} src={user.image} size={32} />
          <div>
            <div className={styles.name}>{user.name}</div>
            <div className={styles.small}>@{user.handle}</div>
          </div>
          <form action={switchAccount} className={styles.switch}>
            <input type="hidden" name="query" value={query} />
            <Button type="submit" variant="ghost" size="sm">Not you?</Button>
          </form>
        </div>

        <h2 className={styles.h2}>It will be able to</h2>
        <ul className={styles.list}>
          <li>make videos in your account, using your credits</li>
          <li>see your videos, credits and plan</li>
          <li>have scripts checked and figures drawn, within your monthly limits</li>
        </ul>
        <p className={styles.small}>
          It cannot see your Google account, change your settings or publish anything. Disconnect it any time from{" "}
          <strong>My videos → Connected apps</strong>.
        </p>

        <form action={decide} className={styles.actions}>
          <input type="hidden" name="query" value={query} />
          <Button type="submit" name="choice" value="deny">Cancel</Button>
          <Button type="submit" name="choice" value="allow" variant="primary">Allow</Button>
        </form>
        {request.client.name && !request.client.client_id.startsWith("https://") ? (
          <p className={styles.fine}>The app chose its own name. Allow it only if you just added Vivaran to {appName} yourself.</p>
        ) : null}
      </Card>
    </Container>
  );
}
