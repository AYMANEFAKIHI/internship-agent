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

export type Row2 = Row & {
  eligibility?: string | null; score_detail?: string | null; pfa_class?: string | null; doc_check?: string | null;
  conversation_status?: string | null; followup_at?: Date | null; source?: string; description?: string | null;
};

// New columns/tables come from `agent migrate`; until then pages show a hint instead of crashing.
export async function safe<T>(q: () => Promise<T>, fallback: T): Promise<{ data: T; migrated: boolean }> {
  try { return { data: await q(), migrated: true }; } catch { return { data: fallback, migrated: false }; }
}


// Error text shown in the UI: never URLs, addresses, tokens or long strings (older rows may predate server-side scrubbing).
export function redact(t: string | null | undefined, max = 140): string {
  return (t ?? "")
    .replace(/[a-z][a-z0-9+.-]*:\/\/\S+/gi, "<url>")
    .replace(/[\w.+-]+@[\w-]+(\.[\w-]+)+/g, "<email>")
    .replace(/(password|passwd|pwd|token|secret|api[_-]?key|authorization)\s*[=:]\s*\S+/gi, "$1=<redacted>")
    .replace(/\b[A-Za-z0-9_-]{32,}\b/g, "<redacted>")
    .replace(/\s+/g, " ").trim().slice(0, max);
}
