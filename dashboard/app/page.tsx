import { sql, Row2, safe } from "@/lib/db";
import { approve, approveAbove, markApplied, reject } from "./actions/review";
export const dynamic = "force-dynamic";

const PFA: Record<string, string> = { pfa_2027: "PFA 2027", stage_other: "Stage (autre)", pfe: "PFE", not_internship: "Pas un stage" };

export default async function Pending({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const f = await searchParams;
  const min = Number(f.min ?? 0) || 0;
  const { data: all, migrated } = await safe(
    () => sql<Row2[]>`select * from applications where status in ('pending_approval','drafted') order by score desc nulls last`, [] as Row2[]);
  const rows = all.filter((r) => (r.score ?? 0) >= min
    && (!f.pfa || r.pfa_class === f.pfa)
    && (!f.src || (r.source ?? "").startsWith(f.src))
    && (f.fix ? (r.status === "drafted" || !(r.doc_check ?? "OK").startsWith("OK")) : true));
  const fixes = all.filter((r) => r.status === "drafted" || !(r.doc_check ?? "OK").startsWith("OK"));
  const [{ sent }] = await sql<{ sent: number }[]>`select count(*)::int as sent from events where event = 'sent' and ts::date = now()::date`;
  const todo = await sql<Row2[]>`select * from applications where status = 'approved' order by score desc nulls last`;
  return (<>
    {!migrated && <div className="card"><b>Migration requise</b> : lancer <code>agent migrate</code> (les colonnes d'évaluation n'existent pas encore).</div>}
    <form className="card" method="get"><b>Filtres</b>{" "}
      score ≥ <input type="number" name="min" defaultValue={min} min={0} max={100} style={{ width: 60 }} />{" "}
      type <select name="pfa" defaultValue={f.pfa ?? ""}><option value="">tous</option>
        {Object.entries(PFA).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>{" "}
      source <input name="src" defaultValue={f.src ?? ""} placeholder="contacts, lever…" style={{ width: 110 }} />{" "}
      <label><input type="checkbox" name="fix" value="1" defaultChecked={!!f.fix} /> à corriger seulement ({fixes.length})</label>{" "}
      <button>Filtrer</button></form>
    <form className="card"><b>Approbation en lot</b> (uniquement les lettres validées) : score ≥{" "}
      <input type="number" name="min" defaultValue={80} min={0} max={100} style={{ width: 60 }} />{" "}
      <button className="ok" formAction={approveAbove}>Approuver</button></form>
    {todo.length > 0 && (<div className="card"><b>Approuvées, à envoyer ou à postuler</b>
      {todo.map((r) => (<form key={r.dedup_key} style={{ margin: "8px 0" }}>
        <input type="hidden" name="key" value={r.dedup_key} />
        {r.score} · {r.company} — {r.title} ·{" "}
        <a href={r.url} target="_blank" rel="noreferrer noopener">postuler</a>{" "}
        {r.contact_email ? "(envoi par email)" : <button formAction={markApplied}>Marquer comme postulé</button>}
      </form>))}</div>)}
    <p>{rows.length} affichée(s) sur {all.length} · {sent} envoyée(s) aujourd'hui</p>
    {rows.map((r) => {
      const docOk = (r.doc_check ?? "OK").startsWith("OK") && r.status === "pending_approval" && (r.draft ?? "").length >= 500;
      return (<div className="card" key={r.dedup_key}>
        <h3><span className="score">{r.score}</span> {r.company} — {r.title}{" "}
          {r.pfa_class && <small>[{PFA[r.pfa_class] ?? r.pfa_class}]</small>}</h3>
        <p>{r.location} · <a href={r.url} target="_blank" rel="noreferrer noopener">offre</a>
           {r.contact_email ? ` · envoi à ${r.contact_email}` : " · candidature manuelle (pas d'email)"}
           {" · "}<a href={`/timeline?key=${encodeURIComponent(r.dedup_key)}`}>chronologie</a></p>
        {!docOk && <p style={{ color: "#b00020" }}><b>À corriger avant approbation</b></p>}
        {r.doc_check && r.doc_check !== "OK" && <pre>{r.doc_check}</pre>}
        {r.score_detail && <details><summary>Pourquoi ce score</summary><pre>{r.score_detail}</pre></details>}
        <details><summary>Lettre générée</summary><pre>{r.draft}</pre></details>
        <form>
          <input type="hidden" name="key" value={r.dedup_key} />
          <button className="ok" formAction={approve} disabled={!docOk}>Approuver</button>
          <button formAction={reject}>Rejeter</button>
        </form>
      </div>);
    })}
  </>);
}
