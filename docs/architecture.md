# Architecture

Validée le 23 décembre 2026. Le socle (jalon 1) est écrit. Les détails de la suite peuvent encore bouger.

## Vue d'ensemble

```
   scout/search                                      scout/dashboard
   boucle autonome                                   API locale + pages
 ┌──────────────────────────┐                      ┌──────────────────────┐
 │ relever → trier → ouvrir │                      │ nouveautés, favoris  │
 │ → filtrer → lire         │                      │ critères, sources    │◄── extension de
 │ → regrouper → enrichir   │                      │ état et consommation │    navigateur
 │ → noter → suivre         │                      └──────────┬───────────┘
 └────────────┬─────────────┘                                 │
              │ annonces, notes     critères, décisions,      │
              ▼                     annonces envoyées         ▼
       ┌─────────────────────── scout/store ───────────────────────┐
       │              SQLite : data/scout.db                       │
       └───────────────────────────────────────────────────────────┘

   scout/brain : appels à Claude + garde-fou      scout/core : vocabulaire commun
```

La recherche et la présentation sont deux processus. L'un peut s'arrêter ou planter sans toucher l'autre. Ils ne s'importent jamais et communiquent par la base. Un test le vérifie à partir de ce tableau.

| Module | Rôle | Peut importer |
|---|---|---|
| `scout/core` | Critères, annonce, bien, réglages, emplacements des fichiers, communes et distances, retrait des coordonnées, trousseau. Aucun accès au réseau | Rien de Scout |
| `scout/store` | Schéma, migrations, lectures et écritures | `core` |
| `scout/brain` | Commande `claude`, jauge, format des réponses | `core`, `store` |
| `scout/search` | Boucle, étapes, sources, alertes e-mail | `core`, `store`, `brain` |
| `scout/dashboard` | API locale, pages, réception de l'extension | `core`, `store`, `brain` |
| `scout/cli.py`, `scout/demo.py` | Commandes et démonstration : lancent une moitié ou l'autre | Tout |
| `extension/` | Extension de navigateur, sans lien avec le code Python | Rien de Scout |

Ce découpage sert aussi à travailler à plusieurs : chaque jalon se divise en lots qui ne touchent pas aux mêmes fichiers ([jalons](roadmap.md)).

## La boucle de recherche

| Étape | Ce qui se passe | Claude |
|---|---|---|
| 1. Relever | Toutes les sources en parallèle. Chacune donne ses annonces en ligne : adresse, identifiant, indices | Non |
| 2. Trier | On écarte ce que l'adresse suffit à exclure : ville, type | Non |
| 3. Ouvrir | On ouvre les fiches jamais vues, lentement, et on lit leurs champs : prix, surface, pièces | Non |
| 4. Filtrer | On applique les critères obligatoires déjà vérifiables, avec le motif d'exclusion | Non |
| 5. Lire | Claude lit la description des annonces restantes, pour ce qui manque | **Oui** |
| 6. Regrouper | Le même bien sur plusieurs sites devient une seule fiche | Rarement, en cas de doute |
| 7. Enrichir | Ventes passées, risques, temps de trajet | Non |
| 8. Noter | Points par critère souhaité, puis avis sur les souhaits libres | **Oui** |
| 9. Suivre | On relit les annonces retenues, une fois par jour au plus : baisse de prix, retrait | Non |

Une annonce hors budget est écartée à l'étape 4 : elle ne consomme rien. Un critère obligatoire qui dépend de la description ou des données publiques est vérifié dès que l'information arrive, après l'étape 5 ou 7.

**Scout n'ouvre jamais la page d'un grand portail.** Une annonce reçue par alerte, extension ou copier-coller saute les étapes 3 et 9, et aucun lien d'un e-mail n'est suivi. L'utilisateur la complète par un nouvel envoi. Pour ces annonces, Scout ne connaît une baisse de prix que si une alerte la signale.

Chaque étape reprend là où elle s'est arrêtée. Une pause ou une coupure ne fait ni perdre ni traiter deux fois une annonce.

Les plans de site pèsent parfois plus de 10 Mo. Un fichier n'est retéléchargé que si le site annonce un changement ; sinon, Scout relit la copie gardée dans `data/cache/`. Une annonce n'est dite retirée qu'après un relevé complet et réussi de sa source : une panne ne vide pas la liste.

Un seul Scout travaille par dossier de données. Il tient un verrou du système tant qu'il tourne, et ce verrou disparaît avec lui, même après une coupure de courant. C'est aussi ce verrou qui dit à `scout status` si Scout est en marche : une boucle qui n'arrive plus à écrire dans sa base passerait sinon pour arrêtée. Si le dossier est déplacé ou remplacé pendant qu'elle tourne, la boucle s'arrête et l'explique.

## Ce que l'utilisateur transmet

Trois entrées complètent le relevé des sites, surtout pour les grands portails.

| Entrée | Chemin |
|---|---|
| Alerte e-mail | La boucle lit la boîte dédiée toutes les dix minutes. Un lecteur par portail en tire des annonces |
| Extension de navigateur | L'utilisateur clique. L'extension envoie la page affichée au tableau de bord, qui la dépose dans la base |
| Copier-coller | Même chemin que l'extension, depuis une page du tableau de bord |

Le tableau de bord retire téléphones et e-mails, puis dépose. C'est la boucle qui lit et note, dans la minute, sans attendre le passage suivant. Pendant une pause à 80 %, l'annonce attend la reprise.

Règles de l'extension :

- Elle n'agit qu'au clic de l'utilisateur et ne lit que l'onglet affiché. Elle n'ouvre, ne fait défiler et ne recharge aucune page.
- Elle ne demande pas d'accès permanent aux sites visités.
- Elle se relie à Scout par un code à usage unique affiché dans le tableau de bord. Son jeton ne permet que de déposer une annonce.
- Point à tester en premier au jalon 5 : Chrome limite depuis la version 142 [l'accès aux adresses locales](https://developer.chrome.com/blog/local-network-access). Si l'extension ne peut pas joindre Scout sans réglage compliqué, elle copiera l'annonce et l'utilisateur la collera.

## Claude et le garde-fou des 80 %

### Lire la jauge

Scout demande sa consommation à la commande officielle :

```
claude -p "/usage" --output-format stream-json --verbose --safe-mode \
  --setting-sources "" --tools "" --strict-mcp-config --no-session-persistence
```

Essais du 23 décembre 2026 avec Claude Code 2.1.332 : réponse en une à deux secondes, 0 token consommé. Chaque ligne de la réponse est un objet JSON, et l'un d'eux porte un rapport, `usage_report`. Scout y lit une ligne par limite, avec son pourcentage et son heure de remise à zéro : `session` pour la fenêtre de 5 heures, `weekly_all` pour la semaine, `weekly_scoped` pour la semaine d'un modèle.

La même réponse contient un texte, que Scout n'utilise pas. Réseau coupé, ce texte redonne d'anciens chiffres sans le signaler, et Scout dépasserait 80 % en croyant avoir de la marge. Le rapport, lui, répond `null` dès que la dernière lecture a plus d'une minute.

Le rapport existe depuis Claude Code 2.1.273 (15 septembre 2026), dans un format annoncé comme expérimental. S'il manque ou s'il change, Scout n'appelle plus Claude et dit quoi mettre à jour.

Lire le jeton de connexion dans le trousseau du système est exclu : les [règles d'Anthropic](https://code.claude.com/docs/en/legal-and-compliance) interdisent aux développeurs de collecter, stocker ou relayer les identifiants Claude.ai.

La réponse décrit aussi l'activité de l'utilisateur, noms de dossiers compris. Scout garde les pourcentages et les heures de remise à zéro. Il n'enregistre ni n'affiche le reste.

### Règles

| Situation | Comportement |
|---|---|
| Moins de 80 % sur 5 heures | La boucle tourne. La jauge est relue avant chaque lot envoyé à Claude |
| 80 % ou plus | **Tout s'arrête**, relevé compris, jusqu'à la remise à zéro. Le tableau de bord affiche l'heure de reprise |
| 80 % ou plus sur la semaine | Même arrêt (décision D16) |
| Jauge illisible | Aucun appel à Claude tant qu'elle le reste, avec un avertissement visible. Le relevé continue |
| Jauge illisible pendant un arrêt | L'arrêt tient au moins jusqu'à l'heure de reprise annoncée : ne plus savoir n'est pas être sous 80 % |
| Claude absent ou déconnecté | Pas d'appel. Le relevé continue, les annonces attendent d'être lues |

La jauge porte sur tout le compte, usage personnel compris. Si l'utilisateur travaille beaucoup avec Claude, Scout lui laisse la place.

Le relevé des annonces ne consomme rien sur l'abonnement : seules la lecture et la notation en utilisent. L'arrêt complet à 80 %, relevé compris, est une décision du projet (D3).

### Appeler Claude

- **Sans outil et sans contexte personnel.** Mode sûr, aucun outil, aucun serveur MCP, aucun réglage ni `CLAUDE.md` de l'utilisateur, dossier vide, aucune trace de session.
- **Avec un texte neutralisé.** Même sans outil, Claude Code prend un « / » en tête de question pour une commande et joint le fichier désigné par « @chemin ». Scout place donc une ligne fixe devant chaque texte et y remplace « @ » par « (at) ». Il coupe aussi les pièces jointes de Claude Code (`CLAUDE_CODE_DISABLE_ATTACHMENTS`) : chaque protection tient si l'autre lâche.
- **Avec une réponse surveillée.** Claude Code ajoute de lui-même au contexte l'adresse e-mail du compte et le chemin du dossier de travail. Une annonce piégée peut donc demander à Claude de les recopier. Au jalon 4, une citation absente du texte de l'annonce sera refusée, et Scout ne tirera jamais d'une réponse une adresse, un lien ou un destinataire.
- **Par lots.** Plusieurs annonces par appel, pour limiter le nombre d'appels. La taille du lot se règle au jalon 4, sur mesures.
- **Avec un format imposé.** L'option `--json-schema` contraint la réponse, vérifiée de nouveau à la réception.
- **Avec le modèle adapté.** Haiku pour lire, Sonnet pour noter, désignés par leur nom court pour suivre les mises à jour.
- **Connexion vérifiée** par `claude auth status`, qui indique si l'utilisateur est connecté sans exposer de jeton.

La documentation annonce que `--bare`, qui ignore la connexion Claude.ai, deviendra le comportement par défaut de `claude -p`. Ce jour-là, la jauge manquera : Scout n'appellera plus Claude et demandera une mise à jour (essayé le 23 décembre 2026 avec cette option).

## Données

| Table | Contenu |
|---|---|
| `searches` | Recherches : nom, critères, niveaux, active ou non |
| `sources` | Réglage et état de chaque source, dernier passage, dernière erreur |
| `listings` | Une ligne par annonce et par site : adresse, faits, première et dernière vue, retrait |
| `captures` | Annonces envoyées par l'extension ou collées, en attente de lecture |
| `properties` | Un bien. Chaque annonce en reçoit un dès son enregistrement ; le regroupement en réunit plusieurs |
| `prices` | Historique des prix |
| `facts` | Un fait par critère, son origine (champ, texte, public) et sa citation |
| `matches` | Résultat d'un bien pour une recherche : verdict, note, raisons |
| `decisions` | Choix de l'utilisateur : gardé, écarté et pourquoi, notes |
| `controls` | Demandes du tableau de bord à la boucle : pause, reprise, passage immédiat, recherche modifiée, essai de la boîte mail. Aucune ne lève l'arrêt à 80 % |
| `loop_state` | Dernier signe de vie de la boucle, pause en cours et son motif, heure de reprise, dernière jauge lue, réglages suivis |
| `runs` | Journal des passages : trouvées, nouvelles, ouvertes, erreurs |
| `requests` | Une ligne par requête : heure, site, adresse, réponse. Sert au rythme, au plafond quotidien et à la preuve |
| `brain_calls` | Appels à Claude : tâche, modèle, tokens |

`sources` et `requests` sont créées au jalon 2, `captures` au jalon 5, les autres au jalon 1.

Verdicts possibles : **retenue**, **à vérifier** (une information obligatoire manque), **écartée** avec son motif. Les annonces écartées restent consultables, pour repérer un critère trop strict.

Quand les critères changent, Scout recalcule les verdicts à partir des faits enregistrés. Il n'ouvre de page et ne rappelle Claude que pour les souhaits libres et pour les annonces écartées avant d'avoir été lues.

## Tableau de bord

| Page | Contenu | Jalon |
|---|---|---|
| Nouveautés | Annonces à trier, les mieux notées d'abord, avec les raisons. Trois onglets : nouvelles, déjà en ligne au premier passage, écartées par Scout | 3 |
| Suivi | Biens gardés : à contacter, visite prévue, visité, abandonné. Notes et baisses de prix | 3 |
| Ma recherche | Critères et niveaux, saisie par formulaire, puis par phrase | 3 et 4 |
| Sources | Activer, brancher les alertes e-mail, voir les pannes | 3 et 5 |
| État | Jauge Claude, pause, dernier passage, journal | 3 |
| Ajouter | Coller une annonce, relier l'extension | 5 |
| Carte | Les annonces sur un fond de carte | 7 |

Pages en HTML, CSS et JavaScript sans étape de compilation : on modifie un fichier, on recharge. `scout demo` ouvrira le tableau de bord avec des annonces inventées, pour travailler l'affichage sans rien relever.

## Réglages techniques

`scout.yaml` est facultatif. Il se place dans le [dossier de Scout](installation.md#ce-qui-est-installé-et-où), à côté de `data`, et n'est lu qu'au lancement : après un changement, il faut relancer Scout. Valeurs par défaut :

```yaml
claude:
  five_hour_max_percent: 80
  weekly_max_percent: 80
  reading_model: haiku
  scoring_model: sonnet
search:
  interval_minutes: 120
  mailbox_minutes: 10
  seconds_between_requests: 3        # par site
  max_pages_per_source_per_day: 300
dashboard:
  port: 5757
```

## Sécurité et vie privée

- **Tableau de bord fermé.** Il écoute sur `127.0.0.1` et exige un jeton local, avec contrôle de l'origine des requêtes.
- **Textes non fiables.** Une annonce ou un e-mail peut contenir des consignes destinées à l'IA. Claude n'a aucun outil, et sa réponse ne déclenche aucune action.
- **Réseau surveillé.** Une adresse trouvée dans une page ne peut pas mener vers le réseau local de l'utilisateur.
- **Boîte mail dédiée.** Scout ne lit qu'une adresse réservée aux alertes, sans rien modifier ni supprimer. Le mot de passe va dans le trousseau du système, jamais en base ni dans les journaux ([détails](sources.md#alertes-e-mail-et-accès-à-la-messagerie)).
- **Coordonnées retirées.** Téléphones et e-mails sont effacés avant tout enregistrement, dans les descriptions comme dans ce que l'extension envoie. Un nom cité dans une description peut y rester.
- **Ce qui sort de la machine.** Les textes d'annonces et les souhaits vont à Claude. L'adresse d'un trajet va à l'IGN. OpenStreetMap et les sites consultés voient la zone recherchée.
- **Photos à distance.** Affichées depuis le site d'origine, sans lui indiquer d'où vient la visite.

## Ce que Scout doit à Sellbird

[Sellbird](https://github.com/ethanplusai/sellbird) a servi d'exemple pour l'idée d'ensemble : un agent local, en boucle, sur l'abonnement Claude de l'utilisateur, avec un tableau de bord. Scout en reprend des idées et **aucune ligne de code** (décision D13).

| Idée | Dans Scout |
|---|---|
| Appeler Claude sans outil ni contexte personnel | `scout/brain` |
| Boucle avec pauses, arrêt propre et durée maximale d'un passage | `scout/search` |
| Tableau de bord local protégé par un jeton | `scout/dashboard` |
| Blocage des adresses du réseau local | `scout/search` |

## Arborescence

```
Scout/
├── AGENTS.md             guide pour les assistants IA : installer Scout, y contribuer (jalon 1)
├── scout/
│   ├── cli.py            commandes (jalon 1)
│   ├── core/             vocabulaire commun
│   ├── store/            base SQLite
│   ├── brain/            Claude et garde-fou
│   ├── search/           moitié « recherche »
│   │   ├── sources/      un fichier par site
│   │   ├── mail/         un lecteur d'alerte par portail (jalon 5)
│   │   ├── local/        agences locales (jalon 6)
│   │   └── enrich/       données publiques (jalon 7)
│   ├── dashboard/        moitié « présentation »
│   │   ├── api/          routes locales (jalon 3)
│   │   └── static/       HTML, CSS, JavaScript
│   └── prompts/          consignes envoyées à Claude
├── extension/            extension de navigateur (jalon 5)
├── packaging/            installeurs (jalon 8)
├── tests/
│   └── fixtures/         annonces inventées
├── docs/                 installation, cadrage, critères, sources, architecture, jalons
└── data/                 base, copies des plans de site et journaux (ignoré par git)
```
