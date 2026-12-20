"use server";
import { revalidatePath } from "next/cache";
import { sql } from "@/lib/db";

// Same state-machine rules as the Python backend: only pending_approval can be approved/rejected.
async function transition(key: string, to: "approved" | "rejected") {
  const r = await sql`update applications set status = ${to}
                      where dedup_key = ${key} and status = 'pending_approval' returning dedup_key`;
  if (r.length) {
    await sql`insert into events (ts, dedup_key, event, detail) values (now(), ${key}, ${to}, 'dashboard')`;
  }
  revalidatePath("/");
}
export async function approve(formData: FormData) { await transition(String(formData.get("key")), "approved"); }
export async function reject(formData: FormData) { await transition(String(formData.get("key")), "rejected"); }
