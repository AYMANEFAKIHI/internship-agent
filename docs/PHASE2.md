# Phase 2 : changements (2026-12-20)

| Domaine | Changement | Fichiers |
|---|---|---|
| Fiabilite | `runs` + statut ok/degraded/failed ; `agent daily` sort en erreur si rien n'a ete score (LLM HS) ou toutes les sources echouent ; `agent health-check` ; permissions Actions minimales | `health.py`, `cli.py`, `daily.yml` |
| Migrations | table `schema_version`, migrations ordonnees (v1-v3) ; `agent migrate` | `store.py` |
| Eligibilite | regles dures AVANT le LLM : centres d'appel, non-stage, PFE, senior, 3+ ans, visa, langue, poste sur site hors Maroc ; classification PFA 2027 ; preuves citees ; requis/souhaite | `eligibility.py`, `pipeline.py` |
| Doublons | meme offre sur deux sites (societe + titre normalises) | `models.py`, `store.py` |
| Lettres | validateur : PFE/PFA, entreprise, troncature, placeholders, langue, chiffres/diplomes inventes, CV joint, destinataire. Bloque `approve`, le dashboard et l'envoi | `validate.py`, `sender.py` |
| Gmail | module lecture seule : classification (refus, entretien, documents, positif, accuse), rattachement, resume, reponse suggeree (brouillon), relances J+7 / J+21 sans doublon | `recruitment.py` |
| Dashboard | filtres (score, type PFA, source, a corriger), pourquoi ce score, conversations/entretiens/relances, chronologie, executions en echec, stats par jour | `dashboard/app/*` |
| Candidature | `agent prepare KEY` : paquet complet + portes de controle, n'envoie rien | `cli.py` |

## Deploiement (dans cet ordre)
1. `git push` : le prochain run Actions applique les migrations (colonnes ajoutees, rien n'est supprime).
2. Ou tout de suite : `agent migrate` avec `DATABASE_URL` dans l'environnement.
3. `cd dashboard && vercel deploy --prod` **apres** la migration (les approbations lisent `doc_check`).
4. Pour reactiver la fiabilite des lettres : `LLM_PROVIDER=gemini agent redraft` quand le quota est revenu, puis `agent validate-all`.

## Limites connues
- Aucun envoi reel n'a eu lieu ; le cron 07:00 UTC n'a pas encore tourne seul.
- `mail-sync` n'a pas ete execute contre la vraie boite (tests avec faux client IMAP uniquement).
- Les 20 lettres « contacts » en base valent « 75 » : a regenerer.
- Eligibilite : regles par mots-cles, pas de comprehension complete ; les rejets sont expliques pour pouvoir les contester.
- Rekrute et Emploi.ma restent bloques pour la lecture des pages (non contourne).
