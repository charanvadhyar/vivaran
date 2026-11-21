"use server";

import { redirect } from "next/navigation";
import { currentUser, signOut } from "@/lib/auth";
import { approve, checkAuthorize, deny, RedirectError, ShowError } from "@/lib/oauth";

/** Allow or Cancel on the Allow page. The request is checked again: the form carries only the query. */
export async function decide(form: FormData) {
  const query = String(form.get("query") ?? "");
  const params = Object.fromEntries(new URLSearchParams(query));
  const user = await currentUser();
  if (!user) redirect(`/login?next=${encodeURIComponent(`/oauth/authorize?${query}`)}`);
  let target: string;
  try {
    const request = await checkAuthorize(params);
    target = form.get("choice") === "allow" ? await approve(request, user.id) : deny(request);
  } catch (e) {
    if (e instanceof RedirectError) target = e.url;
    else if (e instanceof ShowError) target = `/oauth/authorize?${query}`;
    else throw e;
  }
  redirect(target);
}

/** "Not you?": sign out, then sign in again and come back to the same request. */
export async function switchAccount(form: FormData) {
  const query = String(form.get("query") ?? "");
  await signOut({ redirectTo: `/login?next=${encodeURIComponent(`/oauth/authorize?${query}`)}` });
}
