# Audit technique (2026-12-20)

Périmètre : dépôt complet, base Supabase (lecture seule), workflow GitHub Actions. Aucun secret n'apparaît ici.
Méthode : lecture du code, `pytest`, requêtes de comptage sur la base. Aucune config de production modifiée.

## 1. État mesuré
- Tests : 19 passent (mocks uniquement).
- Base : 93 offres = 66 rejected, 20 pending_approval (source `contacts`), 7 approved. Aucune sent/applied.
- Sources : lever:palantir 45, rekrute 13, greenhouse (datadog 4, mongodb 5, gitlab 1), emploi.ma 5, contacts 20.
- Événements : 73 appels LLM comptés, 0 envoi réel, 0 échec enregistré.
- Aucune lettre en base ne contient « PFE » (0/93).

## 2. Fonctionnalités : vérifié / non vérifié
| Fonction | Implémentée | Testée (mock) | Vérifiée en réel |
|---|---|---|---|
| Greenhouse / Lever | oui | oui | oui (3 boards seulement) |
| Remotive | oui | oui | 0 résultat |
| Alertes Rekrute / Emploi.ma (IMAP) | oui | oui | oui (27 mails lus) |
| Enrichissement pages Rekrute/Emploi.ma | oui | oui | non : bloqué (403/Cloudflare), non contourné |
| Scoring Gemini/Groq | oui | oui | oui, quotas gratuits épuisés aujourd'hui |
| Lettres + relecture | oui | partiel | oui, état mixte (redraft interrompu) |
| Envoi SMTP | oui | oui | login seulement + 1 mail à soi-même |
| Cron 07:00 UTC | oui | n/a | non (seulement workflow_dispatch) |
| Dashboard | oui | non | déploiement OK, contenu derrière auth non vérifié |
| Auto-envoi | oui (OFF) | oui | non |

## 3. Constats (par gravité)
**Élevée**
1. `agent daily` retourne 0 même si le LLM est en panne : le run est vert sans rien scorer (`pipeline.run` avale l'exception). Un run raté peut passer pour réussi.
2. Pas de migrations : `create_all` seulement. Toute évolution de schéma est impossible proprement.
3. Envoi : `mail.send` puis `store.save`. Un crash entre les deux peut renvoyer le même mail au run suivant. Il faut une réservation avant envoi (statut intermédiaire ou événement `send_attempt`).
4. Qualité du ciblage : les alertes Rekrute/Emploi.ma sont surtout des centres d'appel ; aucun filtre d'éligibilité dur (niveau, type de stage, durée, visa, langue).
5. 20 brouillons « contacts » en état mixte (anciens textes avec fautes + regénérés). Aucune validation automatique avant PENDING_APPROVAL.

**Moyenne**
6. Le score est un entier sans explication ni preuve ; pas de séparation requis/souhaité.
7. `save()` ne met à jour que status/score/draft ; la description enrichie ou l'email détecté ne sont pas persistés lors d'une mise à jour.
8. Pas d'index sur `events(dedup_key, event, ts)` ; `count_today` fait un scan.
9. Doublons : la clé est `source:external_id`. La même offre sur deux sources (ex. Rekrute et Emploi.ma) n'est pas détectée.
10. Workflow : pas de contrôle de santé, pas de `permissions:` minimales, actions Node 20 dépréciées.
11. `.env` ligne 11 : la valeur n'est pas citée, `source .env` échoue ("bnot: command not found"). pydantic-settings le lit, mais c'est fragile : citer la valeur.

**Faible**
12. Dashboard sans test automatisé.
13. Les 45 boards Greenhouse ajoutés ne sont pas tous vérifiés ; les boards inexistants sont ignorés en silence.

## 4. Sécurité
- `.env`, `data/`, CV et CSV de contacts exclus de git. Secrets GitHub : 5 présents.
- Dashboard : Basic auth, échoue fermé (503 sans mot de passe).
- Aucun envoi sans approbation ; `DRY_RUN=true` partout ; `agent send` absent du workflow.
- Risque résiduel : `AUTO_SEND_*` existe (désactivé). À supprimer si tu ne le veux pas.

## 5. Quotas et coût
Gemini lite + Groq gratuits, Supabase gratuit, Actions gratuit (≈1 min/jour), Vercel hobby. Coût mesuré : 0 USD. Limite réelle : quota LLM quotidien (≈70 appels suffisent à l'épuiser).

## 6. Manques
Santé du run, migrations, éligibilité, explication du score, validateur de lettres, suivi des réponses (Gmail), relances, vues dashboard (échecs, chronologie).
