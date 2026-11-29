"use client";

import { useActionState } from "react";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CopyField } from "../ui/CopyField";
import { Input } from "../ui/Input";
import type { NewKey } from "@/app/admin/actions";
import styles from "./ApiKeyForm.module.css";

/** Make a Shorts API key; the key and webhook secret are shown here once. */
export function ApiKeyForm({ make }: { make: (prev: NewKey, form: FormData) => Promise<NewKey> }) {
  const [made, act, pending] = useActionState<NewKey, FormData>(make, null);
  return (
    <div className={styles.wrap}>
      <form action={act} className={styles.form}>
        <Input name="name" label="For" placeholder="Medhas" required maxLength={60} />
        <Input name="webhook" label="Webhook (optional)" placeholder="https://medhas.app/api/vivaran/webhook" type="url" />
        <Input name="limit" label="Videos a day" type="number" min={1} max={1000} defaultValue={50} />
        <div><Button type="submit" variant="primary" loading={pending}>Make a key</Button></div>
      </form>
      {made?.error ? <Alert tone="danger">{made.error}</Alert> : null}
      {made?.key ? (
        <div className={styles.made}>
          <Alert tone="info">Copy these now: they are not shown again. Put them in {made.name}&rsquo;s settings as
            VIVARAN_API_KEY{made.webhookSecret ? " and the webhook secret" : ""}.</Alert>
          <CopyField label="API key" value={made.key} />
          {made.webhookSecret ? <CopyField label="Webhook secret" value={made.webhookSecret} /> : null}
        </div>
      ) : null}
    </div>
  );
}
