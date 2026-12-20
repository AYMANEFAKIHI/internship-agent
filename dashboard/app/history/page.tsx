import { sql } from "@/lib/db";
export const dynamic = "force-dynamic";

export default async function History() {
  const ev = await sql<{ ts: Date; dedup_key: string; event: string; detail: string | null }[]>`
    select ts, dedup_key, event, detail from events order by id desc limit 200`;
  return (<table><thead><tr><th>Date</th><th>Offre</th><th>Évènement</th></tr></thead><tbody>
    {ev.map((e, i) => (<tr key={i}><td>{new Date(e.ts).toISOString().slice(0, 16)}</td><td>{e.dedup_key}</td><td>{e.event}</td></tr>))}
  </tbody></table>);
}
