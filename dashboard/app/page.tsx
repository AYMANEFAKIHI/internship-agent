import { sql, Row } from "@/lib/db";
import { approve, reject } from "./actions/review";
export const dynamic = "force-dynamic";

export default async function Pending() {
  const rows = await sql<Row[]>`select * from applications where status = 'pending_approval' order by score desc nulls last`;
  const [{ sent }] = await sql<{ sent: number }[]>`select count(*)::int as sent from events where event = 'sent' and ts::date = now()::date`;
  return (<>
    <p>{rows.length} candidature(s) à valider · {sent} envoyée(s) aujourd'hui</p>
    {rows.map((r) => (
      <div className="card" key={r.dedup_key}>
        <h3><span className="score">{r.score}</span> {r.company} — {r.title}</h3>
        <p>{r.location} · <a href={r.url} target="_blank" rel="noreferrer noopener">offre</a>
           {r.contact_email ? ` · envoi à ${r.contact_email}` : " · candidature manuelle (pas d'email)"}</p>
        <details><summary>Lettre générée</summary><pre>{r.draft}</pre></details>
        <form>
          <input type="hidden" name="key" value={r.dedup_key} />
          <button className="ok" formAction={approve}>Approuver</button>
          <button formAction={reject}>Rejeter</button>
        </form>
      </div>))}
  </>);
}
