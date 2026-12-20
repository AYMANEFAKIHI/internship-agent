import postgres from "postgres";

// Percent-encode the password so special characters such as "@" cannot break the URL.
function normalizeUrl(url: string): string {
  const m = url.match(/^(postgres(?:ql)?):\/\/(.*)@([^@]+)$/s);
  if (!m) return url;
  const i = m[2].indexOf(":");
  const user = m[2].slice(0, i), pw = m[2].slice(i + 1);
  if (pw.includes("%")) return url;
  return `postgresql://${encodeURIComponent(user)}:${encodeURIComponent(pw)}@${m[3]}`;
}

// Server-side only. DATABASE_URL is never sent to the browser.
const globalForDb = globalThis as unknown as { sql?: ReturnType<typeof postgres> };
export const sql = globalForDb.sql ?? postgres(normalizeUrl(process.env.DATABASE_URL!), { ssl: "require", max: 3 });
if (process.env.NODE_ENV !== "production") globalForDb.sql = sql;

export type Row = {
  dedup_key: string; title: string; company: string; location: string | null; url: string;
  status: string; score: number | null; draft: string | null; contact_email: string | null;
};
