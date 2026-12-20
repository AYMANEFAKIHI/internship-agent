import { sql } from "@/lib/db";
export const dynamic = "force-dynamic";

export default async function Timeline({ searchParams }: { searchParams: Promise<{ key?: string }> }) {
  const { key } = await searchParams;
  if (!key) return <p>Aucune candidature sélectionnée.</p>;
  const ev = await sql<{ ts: Date; event: string; detail: string | null }[]>`
    select ts, event, detail from events where dedup_key = ${key} order by id asc`;
  return (<><h3>Chronologie · {key}</h3><table><thead><tr><th>Date (UTC)</th><th>Évènement</th><th>Détail</th></tr></thead><tbody>
    {ev.map((e, i) => (<tr key={i}><td>{new Date(e.ts).toISOString().slice(0, 16).replace("T", " ")}</td><td>{e.event}</td><td>{(e.detail ?? "").slice(0, 160)}</td></tr>))}
  </tbody></table></>);
}
