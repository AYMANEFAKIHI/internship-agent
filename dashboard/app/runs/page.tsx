import { sql, safe, redact } from "@/lib/db";
export const dynamic = "force-dynamic";

type Run = { id: number; started: Date; finished: Date | null; status: string; stats: string | null; error: string | null };

export default async function Runs() {
  const r = await safe(() => sql<Run[]>`select * from runs order by id desc limit 30`, [] as Run[]);
  const ev = await sql<{ day: string; event: string; n: number }[]>`
    select ts::date::text as day, event, count(*)::int as n from events
    where ts > now() - interval '14 days' and event in ('pending_approval','rejected','sent','send_failed','send_blocked','email_classified')
    group by 1,2 order by 1 desc`;
  const failed = r.data.filter((x) => x.status !== "ok");
  return (<>
    {!r.migrated && <div className="card"><b>Migration requise</b> : lancer <code>agent migrate</code>.</div>}
    <div className="card"><b>Automatisations en échec ou dégradées (30 dernières) : {failed.length}</b>
      {failed.map((x) => <div key={x.id} style={{ color: x.status === "failed" ? "#b00020" : "#8a5a00" }}>
        #{x.id} {new Date(x.started).toISOString().slice(0, 16).replace("T", " ")} · {x.status} · {redact(x.error)}</div>)}</div>
    <table><thead><tr><th>Run</th><th>Début (UTC)</th><th>Statut</th><th>Nouvelles/vues</th><th>Rejetées (éligibilité)</th><th>Scorées</th><th>Lettres bloquées</th></tr></thead><tbody>
      {r.data.map((x) => { const s = JSON.parse(x.stats || "{}"); return (
        <tr key={x.id}><td>#{x.id}</td><td>{new Date(x.started).toISOString().slice(0, 16).replace("T", " ")}</td><td>{x.status}</td>
          <td>{s.new ?? 0}/{s.fetched ?? 0}</td><td>{s.ineligible ?? 0}</td><td>{s.scored ?? 0}</td><td>{s.doc_blocked ?? 0}</td></tr>); })}
    </tbody></table>
    <h3>Évènements par jour (14 jours)</h3>
    <table><thead><tr><th>Jour</th><th>Évènement</th><th>Nombre</th></tr></thead><tbody>
      {ev.map((e, i) => <tr key={i}><td>{e.day}</td><td>{e.event}</td><td>{e.n}</td></tr>)}</tbody></table>
  </>);
}
