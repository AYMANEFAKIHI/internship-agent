"use server";
import { revalidatePath } from "next/cache";
import { sql } from "@/lib/db";

// Same state-machine rules as the Python backend: only pending_approval can be approved/rejected.
async function transition(key: string, to: "approved" | "rejected") {
  const r = await sql`update applications set status = ${to}
                      where dedup_key = ${key} and status = 'pending_approval'
                      and (${to} <> 'approved' or length(coalesce(draft, '')) >= 500)
                      and (${to} <> 'approved' or coalesce(doc_check, 'OK') like 'OK%') returning dedup_key`;
  if (r.length) {
    await sql`insert into events (ts, dedup_key, event, detail) values (now(), ${key}, ${to}, 'dashboard')`;
  }
  revalidatePath("/");
}
export async function approve(formData: FormData) { await transition(String(formData.get("key")), "approved"); }
export async function reject(formData: FormData) { await transition(String(formData.get("key")), "rejected"); }

export async function approveAbove(formData: FormData) {
  const min = Number(formData.get("min"));
  if (!Number.isFinite(min)) return;
  const r = await sql`update applications set status = 'approved'
                      where status = 'pending_approval' and score >= ${min}
                        and length(coalesce(draft, '')) >= 500 and coalesce(doc_check, 'OK') like 'OK%' returning dedup_key`;
  for (const { dedup_key } of r) {
    await sql`insert into events (ts, dedup_key, event, detail) values (now(), ${dedup_key}, 'approved', ${"bulk >= " + min})`;
  }
  revalidatePath("/");
}

export async function markApplied(formData: FormData) {
  const key = String(formData.get("key"));
  const r = await sql`update applications set status = 'applied' where dedup_key = ${key} and status = 'approved' returning dedup_key`;
  if (r.length) await sql`insert into events (ts, dedup_key, event, detail) values (now(), ${key}, 'applied', 'manual, dashboard')`;
  revalidatePath("/");
}
