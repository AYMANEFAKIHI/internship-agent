import { sql, Row } from "@/lib/db";
import { approve, approveAbove, markApplied, reject } from "./actions/review";
export const dynamic = "force-dynamic";

export default async function Pending() {
  const rows = await sql<Row[]>`select * from applications where status = 'pending_approval' order by score desc nulls last`;
  const [{ sent }] = await sql<{ sent: number }[]>`select count(*)::int as sent from events where event = 'sent' and ts::date = now()::date`;
  const todo = await sql<Row[]>`select * from applications where status = 'approved' order by score desc nulls last`;
  return (<>
    <form className="card"><b>Approbation en lot</b> : approuver toutes les offres avec un score ≥{" "}
      <input type="number" name="min" defaultValue={75} min={0} max={100} style={{ width: 60 }} />{" "}
      <button className="ok" formAction={approveAbove}>Approuver</button></form>
    {todo.length > 0 && (<div className="card"><b>Approuvées, à envoyer ou à postuler</b>
      {todo.map((r) => (<form key={r.dedup_key} style={{ margin: "8px 0" }}>
        <input type="hidden" name="key" value={r.dedup_key} />
        {r.score} · {r.company} — {r.title} ·{" "}
        <a href={r.url} target="_blank" rel="noreferrer noopener">postuler</a>{" "}
        {r.contact_email ? "(envoi par email)" : <button formAction={markApplied}>Marquer comme postulé</button>}
      </form>))}</div>)}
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
