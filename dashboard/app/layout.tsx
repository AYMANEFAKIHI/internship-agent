import "./globals.css";
export const metadata = { title: "Internship Agent" };
export default function Root({ children }: { children: React.ReactNode }) {
  return (<html lang="fr"><body><header><b>Internship Agent</b> <nav>
    <a href="/">À valider</a> <a href="/conversations">Conversations</a> <a href="/runs">Exécutions</a> <a href="/reports">Rapports</a> <a href="/history">Historique</a>
  </nav></header><main>{children}</main></body></html>);
}
