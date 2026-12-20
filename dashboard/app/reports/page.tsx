import { sql, safe, redact } from "@/lib/db";
export const dynamic = "force-dynamic";

type R = { report_id: string; report_date: string; status: string; partial: number; day_status: string | null; discovered: number;
  relevant: number; awaiting: number; recruiter_msgs: number; errors: number; attempts: number; sent_at: Date | null;
  next_attempt_at: Date | null; last_error: string | null };

const colour = (s: string) => (s === "sent" ? "#1b7f3b" : s === "retry" || s === "sending" ? "#8a5a00" : "#b00020");

export default async function Reports() {
  const r = await safe(() => sql<R[]>`select * from report_deliveries order by report_date desc limit 60`, [] as R[]);
  const bad = r.data.filter((x) => x.status !== "sent");
  return (<>
    {!r.migrated && <div className="card"><b>Migration requise</b> : lancer <code>agent migrate</code> (table report_deliveries).</div>}
    <div className="card"><b>Rapports quotidiens non livrés : {bad.length}</b>
      {bad.map((x) => <div key={x.report_id} style={{ color: colour(x.status) }}>
        {x.report_date} · {x.status} · {x.attempts} tentative(s){x.next_attempt_at ? ` · prochaine ${new Date(x.next_attempt_at).toISOString().slice(0, 16)}Z` : ""}
        {x.last_error ? ` · ${redact(x.last_error)}` : ""}</div>)}</div>
    <table><thead><tr><th>Jour (Casablanca)</th><th>Livraison</th><th>Journée</th><th>Découvertes</th><th>Pertinentes</th><th>À valider</th>
      <th>Messages recruteurs</th><th>Erreurs</th><th>Envoyé (UTC)</th><th>Tentatives</th></tr></thead><tbody>
      {r.data.map((x) => (<tr key={x.report_id}><td>{x.report_date}{x.partial ? " (partiel)" : ""}</td>
        <td style={{ color: colour(x.status) }}>{x.status}</td><td>{x.day_status}</td><td>{x.discovered}</td><td>{x.relevant}</td>
        <td>{x.awaiting}</td><td>{x.recruiter_msgs}</td><td>{x.errors}</td>
        <td>{x.sent_at ? new Date(x.sent_at).toISOString().slice(0, 16).replace("T", " ") : "-"}</td><td>{x.attempts}</td></tr>))}
    </tbody></table>
  </>);
}
