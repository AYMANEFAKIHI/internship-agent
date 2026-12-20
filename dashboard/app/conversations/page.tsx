import { sql, safe } from "@/lib/db";
export const dynamic = "force-dynamic";

const LABEL: Record<string, string> = { interview: "Entretien", needs_documents: "Documents demandés", positive: "Réponse positive",
  rejected: "Refus", acknowledged: "Accusé de réception", replied: "Réponse (à lire)" };

type App = { dedup_key: string; company: string; title: string; status: string; conversation_status: string | null; followup_at: Date | null };
type Mail = { dedup_key: string | null; received: Date; sender: string; subject: string; category: string; evidence: string; summary: string; suggested_reply: string };

export default async function Conversations() {
  const a = await safe(() => sql<App[]>`select dedup_key, company, title, status, conversation_status, followup_at
    from applications where status in ('sent','applied') order by conversation_status nulls last, company`, [] as App[]);
  const m = await safe(() => sql<Mail[]>`select dedup_key, received, sender, subject, category, evidence, summary, suggested_reply
    from emails order by received desc limit 100`, [] as Mail[]);
  if (!a.migrated || !m.migrated) return <div className="card"><b>Migration requise</b> : lancer <code>agent migrate</code>, puis <code>agent mail-sync</code>.</div>;
  const now = Date.now();
  const due = a.data.filter((x) => !x.conversation_status && x.followup_at && new Date(x.followup_at).getTime() <= now);
  const interviews = a.data.filter((x) => x.conversation_status === "interview");
  const cat = (c: string) => LABEL[c === "auto_ack" ? "acknowledged" : c === "document_request" ? "needs_documents" : c] ?? "Autre";
  return (<>
    <p>Lecture seule de ta boîte Gmail. Rien n'est envoyé : les réponses suggérées sont des brouillons.</p>
    <div className="card"><b>Entretiens ({interviews.length})</b>
      {interviews.map((x) => <div key={x.dedup_key}>{x.company} — {x.title} · <a href={`/timeline?key=${encodeURIComponent(x.dedup_key)}`}>chronologie</a></div>)}</div>
    <div className="card"><b>Relances à faire ({due.length})</b>
      {due.map((x) => <div key={x.dedup_key}>{x.company} · prévue le {new Date(x.followup_at!).toISOString().slice(0, 10)} · <code>agent followup-done {x.dedup_key}</code> après envoi</div>)}</div>
    <div className="card"><b>Candidatures envoyées ({a.data.length})</b>
      {a.data.map((x) => <div key={x.dedup_key}>{x.company} — {x.title} · {x.conversation_status ? LABEL[x.conversation_status] ?? x.conversation_status : "pas de réponse"}</div>)}</div>
    {m.data.map((x, i) => (<div className="card" key={i}>
      <b>{cat(x.category)}</b> · {x.sender} · {new Date(x.received).toISOString().slice(0, 10)} {x.dedup_key ? "" : "· non rattaché à une candidature"}
      <p>{x.subject}</p><p>{x.summary}</p>
      {x.evidence && <small>preuve : « {x.evidence} »</small>}
      {x.suggested_reply && <details><summary>Réponse suggérée (brouillon)</summary><pre>{x.suggested_reply}</pre></details>}
    </div>))}
  </>);
}
