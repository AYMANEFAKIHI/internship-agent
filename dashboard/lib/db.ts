import postgres from "postgres";

// Server-side only. DATABASE_URL is never sent to the browser.
const globalForDb = globalThis as unknown as { sql?: ReturnType<typeof postgres> };
export const sql = globalForDb.sql ?? postgres(process.env.DATABASE_URL!, { ssl: "require", max: 3 });
if (process.env.NODE_ENV !== "production") globalForDb.sql = sql;

export type Row = {
  dedup_key: string; title: string; company: string; location: string | null; url: string;
  status: string; score: number | null; draft: string | null; contact_email: string | null;
};
