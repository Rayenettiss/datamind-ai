# Frontend

Application Next.js dans `frontend/` : pages, composants, modules `lib/`, flux de données du Live Run, règle des tokens de design et principe d'honnêteté. L'interface est en anglais ; la documentation est en français.

Retour : [README](../README.md) · Voir aussi : [API](api.md), [Architecture (événements)](architecture.md#protocole-dévénements), [Tests](testing.md)

## Sommaire

- [Stack et commandes](#stack-et-commandes)
- [Pages](#pages)
- [Composants](#composants)
- [Modules lib](#modules-lib)
- [Flux de données du Live Run](#flux-de-données-du-live-run)
- [Règle des tokens de design](#règle-des-tokens-de-design)
- [Principe d'honnêteté](#principe-dhonnêteté)
- [Limites connues](#limites-connues)

## Stack et commandes

| Élément | Version / usage |
|---|---|
| Next.js | 16.2.9, App Router, composants client (`"use client"`) |
| React | 19.2.4 |
| Tailwind CSS | 4 (`@import "tailwindcss"` dans `globals.css`, pas de fichier de configuration Tailwind) |
| Autres | `lucide-react` (icônes), `react-dropzone` (envoi de fichier), polices `Inter` et `JetBrains Mono` via `next/font/google` |
| Alias | `@/` pointe vers `frontend/` (voir `tsconfig.json`) |

`frontend/AGENTS.md` (référencé par `frontend/CLAUDE.md`) prévient que cette version de Next.js a des changements incompatibles : lire `node_modules/next/dist/docs/` avant de modifier des conventions du framework.

```powershell
# Windows (PowerShell), depuis frontend/
npm ci
Copy-Item .env.local.example .env.local
npm run dev      # http://localhost:3000
npm run lint     # ESLint (config next/core-web-vitals + typescript)
npm run build    # compilation de production
```

```bash
# macOS / Linux
npm ci && cp .env.local.example .env.local
npm run dev
```

`NEXT_PUBLIC_API_URL` (défaut `http://localhost:8000`) est intégrée au bundle : redémarrer `npm run dev` après changement. `npm run build` télécharge les polices Google : il demande un accès réseau. Dans ce travail, `npm run lint` et `npx tsc --noEmit` ont été exécutés sans erreur ; la compilation de production n'a pas été relancée.

## Pages

Mise en page commune (`app/layout.tsx`) : `ToastProvider`, barre latérale (`Sidebar`), barre supérieure (`Topbar`) et zone principale défilante.

| Route | Fichier | Écran | Contenu |
|---|---|---|---|
| `/` | `app/page.tsx` | (aucun) | Message statique « Select a section from the sidebar to get started. » |
| `/dashboard` | `app/dashboard/page.tsx` | **Dashboard** | Quatre cartes (Total Runs, Avg. Cost, Success Rate, Avg. Duration) alimentées par `GET /stats`, tableau « Recent Runs » (5 lignes, pagination) par `GET /runs`, lien « View all ». États : chargement, erreur avec « Retry », vide avec bouton « New Analysis » |
| `/new` | `app/new/page.tsx` | **New Analysis** | Zone de dépôt (CSV, JSON, XLSX, 50 Mo max côté client), champ Objective, bouton « Run analysis » ; envoie `POST /analyse/`, affiche un toast « Analysis started » et redirige vers `/run/<job_id>` |
| `/run/[job_id]` | `app/run/[job_id]/page.tsx` | **Live Run** | Barre de progression en 4 étapes (PLANNING, EXECUTING, CRITIQUING, REPORTING), temps écoulé, flux d'activité des agents, panneau de détail (plan, script, revue, résumé), bandeau de reconnexion, avis non bloquants, encadré d'échec avec code d'erreur |
| `/history` | `app/history/page.tsx` | (liste) | Tous les runs, filtres All / DONE / FAILED / RUNNING, pagination serveur de 20 |
| `/history/[job_id]` | `app/history/[job_id]/page.tsx` | **Report Preview** | Fil d'Ariane, bouton « Download PDF », aperçu PDF (iframe, repli HTML), tableau Risk Factors, panneau « Analysis Details » (fichier, objectif, durée, tokens, coût, agents engagés) |

Redirections : à la fin d'un run `DONE`, la page Live Run affiche un toast « Analysis complete » puis redirige vers `/history/<job_id>` après 1,5 s ; un run `FAILED` affiche un toast d'erreur et reste sur la page.

## Composants

| Composant | Fichier | Rôle |
|---|---|---|
| `Sidebar` | `components/Sidebar.tsx` | Navigation Dashboard / New Analysis / History, bouton « + New Analysis » |
| `Topbar` | `components/Topbar.tsx` | Barre supérieure. Les boutons d'aide et de notifications et l'avatar « MR » sont des éléments d'interface sans fonction |
| `StatusBadge` | `components/StatusBadge.tsx` | Pastille PENDING / RUNNING (animée) / DONE / FAILED |
| `Toast` | `components/Toast.tsx` | `ToastProvider` et `useToast()` (`success`, `error`, `info`) ; en bas à droite, disparition après 5 s, `role="status"` et `aria-live="polite"`, sans dépendance |
| `States` | `components/States.tsx` | `LoadingState`, `EmptyState` (avec action), `ErrorState` (avec « Retry ») |
| `RiskFactorsTable` | `components/RiskFactorsTable.tsx` | Tableau Factor / Description / Impact ; pastilles Risk (négatif), Favorable (positif), Watch (neutre) ; « No risk factors reported. » si vide |
| `RunsTable` | `components/RunsTable.tsx` | Tableau paginé : Objective (lien vers `/history/<id>` si terminé, `/run/<id>` sinon), Source, Status, Started, Duration, Tokens, Cost, Actions (« Download » si DONE avec PDF, « Watch » si en cours, « Details » si FAILED). Mode `compact` sans Source ni Started |

## Modules lib

| Module | Contenu |
|---|---|
| `lib/api.ts` | `API_BASE_URL`, classe `ApiError(status, message)`, `fetchJson` (échec réseau : `ApiError(0, "Couldn't reach the backend. Check that it is running.")`, corps `detail` des erreurs HTTP), `startAnalysis` (`POST /analyse/`), `getStats`, `listRuns`, `getRunLogs`, `getReport`, `getResult`, `getEvents`, `reportPdfUrl(id, download)`, `reportHtmlUrl`, `streamUrl` |
| `lib/types.ts` | Types miroirs des réponses de l'API et des événements (`RunSummary`, `Stats`, `PipelineResult`, `ReporterReport`, `StreamEvent`, etc.) |
| `lib/format.ts` | `formatDuration` (HH:MM:SS ou « — »), `formatCost` (`$0.0123`, « est. » si estimé, « Not tracked yet » si `null`), `formatTokens`, `formatPercent`, `formatDate` |
| `lib/useJobStream.ts` | Hook WebSocket avec reconnexion et rejeu de l'historique |
| `lib/jobReducer.ts` | Réducteur pur `applyEvent`, état initial, `stateFromResult` |

## Flux de données du Live Run

```mermaid
sequenceDiagram
    participant Page as Page /run/job_id
    participant API as API
    participant WS as WebSocket

    Page->>API: GET /result/job_id
    API-->>Page: état courant (hydratation)
    Note over Page: si le job n'est pas terminé, activer useJobStream
    Page->>WS: connexion /stream/job_id
    WS-->>Page: ouverture : attempts remis à 0
    Page->>API: GET /events/job_id
    API-->>Page: historique complet
    Page->>Page: applyEvent pour chaque événement (seq déjà vu ignoré)
    WS-->>Page: événements en direct
    Note over Page: PIPELINE_DONE : toast puis redirection vers l'historique
```

**Hydratation.** À l'ouverture, `getResult` reconstruit l'état d'un job déjà terminé (`stateFromResult` : agents marqués terminés, Critic « skipped » si aucune tentative échouée). Le réducteur de page refuse d'écraser un état plus avancé reçu par le flux. Le flux n'est activé que si le job n'est pas terminé (`enabled: hydrated && !job.finished`).

**`useJobStream(jobId, { enabled, onEvent })`** retourne `{ connection, retryIn, retryNow }` avec `connection` valant `connecting`, `open`, `reconnecting` ou `failed`.

- À l'ouverture du WebSocket : compteur de tentatives remis à 0, puis `getEvents` et rejeu de chaque événement via `onEvent` (l'échec de cet appel est ignoré).
- Sur `onclose` ou `onerror` (une seule fois par socket) : reconnexion après `min(30 000, 1000 × 2^tentative)` ms plus une gigue aléatoire de 0 à 300 ms, soit environ 1, 2, 4, 8, 16, puis 30 s ; après **8** tentatives consécutives sans ouverture, état `failed`.
- `retryIn` donne le décompte en secondes affiché dans la bannière « Reconnecting in Ns… » ; `failed` affiche « Live connection lost — showing last known state. » ; le bouton « Retry » appelle `retryNow`.
- Nettoyage complet (timers, socket, gestionnaires) au démontage ou quand `enabled` passe à faux ; compatible avec le double montage du mode strict de React. Le callback `onEvent` est lu via une référence pour ne pas relancer la connexion.

**`applyEvent` (réducteur pur).**

- Déduplication : si `evt.seq` est un nombre et `seq <= lastSeq`, l'événement est ignoré ; sans `seq`, il est appliqué. Le suivi est un seuil (`lastSeq`), pas un ensemble.
- `PIPELINE_DONE` : statut `DONE` ou `FAILED`, résultat, erreur et code, `finished = true`. `PIPELINE_FAILED` : `FAILED` avec `error` et `error_code`.
- Agent `SYSTEM` avec `warning` : avis non bloquant. Un `warning` d'un agent (troncature) : avis préfixé du nom de l'agent. `status: "context"` : stocké dans `contextNotes`.
- `running`, `skipped`, `done` : mise à jour de l'activité de l'agent (contenu, nombre de tentatives, heure de réception) ; `report_available` du Reporter active l'indicateur de rapport.

**Page de détail du rapport.** `getRunLogs` et `getReport` sont appelés en parallèle. Aperçu : PDF si `pdf_url`, sinon HTML si `html_url` (avec note), sinon résumé et détails d'échec (code d'erreur, message).

## Règle des tokens de design

- Toutes les couleurs, surfaces et rôles d'agent sont des variables CSS déclarées dans `:root` de `app/globals.css` (par exemple `--color-surface-container`, `--color-agent-planner`, `--color-error`).
- Dans les composants, elles sont consommées avec des **valeurs arbitraires Tailwind** : `bg-[var(--color-surface-container)]`, `text-[var(--color-on-surface-variant)]`, `border-[var(--color-outline-variant)]`. Jamais de couleur codée en dur, et **jamais de tokens ajoutés à une configuration Tailwind** (il n'y en a pas).
- Un nouveau token se déclare dans `:root` de `globals.css`. Exemple de la phase 4 : `--color-impact-positive: var(--color-agent-executor)`, `--color-impact-negative: var(--color-error)`, `--color-impact-neutral: var(--color-agent-critic)`.
- Échelle typographique : classes utilitaires `.text-display-lg`, `.text-headline-md`, `.text-body-md`, `.text-body-sm`, `.text-code-md`, `.text-label-caps` définies dans `globals.css` (issues du fichier de design `DESIGN.md`, qui vit dans le projet claude.ai et non dans ce dépôt).
- Motif des pastilles colorées : fond `` `${color}1A` `` (couleur à 10 % d'opacité, valeur hexadécimale) et texte `color` ; valable parce que les tokens concernés sont des couleurs hexadécimales.

## Principe d'honnêteté

Aucune donnée n'est fabriquée à l'écran :

- Coût ou tokens `null` : « Not tracked yet » (cartes du Dashboard, panneau d'analyse), « — » dans les tableaux.
- Le coût est toujours présenté comme une estimation (« $0.0123 est. », « (estimated) » quand `tokens_source` vaut `estimated`).
- Taux de réussite sans run terminé : « — » avec « No finished runs yet » ; durée absente : « — ».
- Le Critic « skipped » (aucune erreur) est distinct de « done ».
- Le bouton « Download PDF » est désactivé (avec infobulle) quand il n'y a pas de PDF ; le repli HTML est signalé par une note.
- Les erreurs réseau et HTTP sont affichées (avec « Retry ») plutôt qu'un état vide trompeur.
- Les faux boutons (Stop, Replay) et les chiffres de démonstration (« +4 % », jeu de données factice) ont été retirés.

## Limites connues

Constats relevés en relisant le code (non corrigés) :

- `Topbar` : boutons d'aide et de notifications inertes ; avatar « MR » codé en dur. La page `/` est un simple message.
- `contextNotes` est alimenté par le réducteur mais n'est affiché nulle part : l'information « N plan(s) similaire(s) injecté(s) » n'apparaît donc pas à l'écran (elle reste dans `agent_logs`).
- La déduplication par seuil `lastSeq` suppose un ordre croissant : si des événements en direct d'un `seq` supérieur arrivent avant la fin de l'appel `getEvents` à l'ouverture, les événements plus anciens renvoyés ensuite par l'historique seraient ignorés. Fenêtre de course courte, non observée en pratique.
- Le chronomètre « Elapsed Time » démarre au chargement de la page, pas au début du run : il repart de zéro après un rechargement.
- Un `job_id` inconnu donne `PENDING` côté API : la page Live Run attend alors indéfiniment (« Waiting for agents to report in… »).
- Le fil d'Ariane de la page de rapport affiche toujours `<titre>.pdf`, même sans PDF.
- La barre latérale ne met pas en surbrillance « History » ou « New Analysis » sur `/run/...` (le test d'activité est un préfixe de chemin).
- Les attributs de la balise `<html>` indiquent `lang="en"`.
- Aucun test automatisé du frontend : vérification par lint et compilation TypeScript seulement.
