import type { Connection } from "@/lib/oauth";
import { AddToApps } from "./AddToApps";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { CopyField } from "../ui/CopyField";
import styles from "./ConnectorCard.module.css";

function when(d: Date | null): string {
  if (!d) return "not used yet";
  const days = Math.floor((Date.now() - new Date(d).getTime()) / 86_400_000);
  return days <= 0 ? "used today" : days === 1 ? "used yesterday" : `used ${days} days ago`;
}

/** The one connector address everyone adds, and the apps this account has allowed. */
export function ConnectorCard({ address, local, connections, disconnect, retireOld }: {
  address: string; local: boolean; connections: Connection[];
  disconnect: (form: FormData) => Promise<void>; retireOld: () => Promise<void>;
}) {
  return (
    <Card title="Connect Vivaran" subtitle="Add Vivaran to your assistant once. You sign in to Vivaran when you connect, and every video you ask for lands here.">
      <div style={{ margin: "14px 0" }}><AddToApps /></div>
      <p className={styles.note}>Or paste the address yourself:</p>
      <div style={{ margin: "6px 0 12px" }}><CopyField value={address} label="Connector address" /></div>
      {local ? <p className={styles.note}>Right now it only works on this computer; Claude and ChatGPT need the site on an https address.</p> : null}

      <h3 className={styles.h3}>Connected apps</h3>
      {connections.length ? (
        <ul className={styles.list}>
          {connections.map((c) => (
            <li key={c.id} className={styles.row}>
              <div>
                <div className={styles.name}>{c.name ?? c.redirect_host}</div>
                <div className={styles.meta}>{c.redirect_host} · {when(c.last_used_at)}</div>
              </div>
              <form action={disconnect}>
                <input type="hidden" name="id" value={c.id} />
                <Button type="submit" size="sm" variant="ghost">Disconnect</Button>
              </form>
            </li>
          ))}
        </ul>
      ) : <p className={styles.note}>None yet. Apps you allow appear here, and you can disconnect them any time.</p>}

      <form action={retireOld} className={styles.old}>
        <span>Added Vivaran before 22 November 2026 with a private address (/u/…/mcp)? It still works.</span>
        <Button type="submit" size="sm" variant="ghost">Turn the old address off</Button>
      </form>
    </Card>
  );
}
