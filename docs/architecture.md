# Architecture

Validée le 23 décembre 2026. Le socle, la collecte, le tableau de bord et la lecture par Claude (jalons 1 à 4) sont écrits. Ce qui porte le numéro d'un autre jalon reste à faire et peut encore bouger.

## Vue d'ensemble

```
   scout/search                                      scout/dashboard
   boucle autonome                                   API locale + pages
 ┌──────────────────────────┐                      ┌──────────────────────┐
 │ relever → trier → ouvrir │                      │ nouveautés, suivi    │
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
| `scout/core` | Critères, annonce, bien, réglages, emplacements des fichiers, verrou, communes et distances, retrait des coordonnées, trousseau (jalon 5). Aucun accès au réseau | Rien de Scout |
| `scout/store` | Schéma, migrations, lectures et écritures | `core` |
| `scout/brain` | Commande `claude`, jauge, format et contrôle des réponses | `core`, `store` |
| `scout/search` | Boucle, étapes, sources, alertes e-mail (jalon 5) | `core`, `store`, `brain` |
| `scout/dashboard` | API locale, pages, réception de l'extension (jalon 5) | `core`, `store`, `brain` |
| `scout/cli.py`, `scout/demo.py`, `scout/demo_claude.py`, `scout/demo_photos.py` | Commandes et démonstration : lancent une moitié ou l'autre | Tout |
| `extension/` | Extension de navigateur, sans lien avec le code Python | Rien de Scout |

Ce découpage sert aussi à travailler à plusieurs : chaque jalon se divise en lots qui ne touchent pas aux mêmes fichiers ([jalons](roadmap.md)).

## La boucle de recherche

| Étape | Ce qui se passe | Claude |
|---|---|---|
| 1. Relever | Toutes les sources en parallèle. Chacune donne ses annonces en ligne : adresse, identifiant, indices | Non |
| 2. Trier | On écarte ce que l'adresse suffit à exclure : ville, type | Non |
| 3. Ouvrir | On ouvre les fiches jamais vues, lentement, et on lit leurs champs : prix, surface, pièces | Non |
| 4. Filtrer | On applique les critères obligatoires déjà vérifiables, avec le motif d'exclusion | Non |
| 5. Lire | Claude lit la description des annonces restantes, pour ce qui manque. Chaque information vient avec la phrase qui la prouve | **Oui** |
| 6. Regrouper | Le même bien sur plusieurs sites devient une seule fiche | Rarement, en cas de doute |
| 7. Enrichir | Ventes passées, risques, temps de trajet | Non |
| 8. Noter | Claude donne son avis sur les souhaits libres et résume le bien en une phrase. Scout calcule la [note](criteres.md#la-note) | **Oui** |
| 9. Suivre | On relit les annonces retenues, une fois par jour au plus : baisse de prix, retrait. Et une fois par semaine, celles que seul leur prix écarte, de 10 % au plus : ce sont les prochaines à baisser | Non |

Les étapes 1 à 5, 8 et 9 sont écrites. Le regroupement vient au jalon 6, les données publiques au jalon 7.

Une annonce hors budget est écartée à l'étape 4 : elle ne consomme rien. Un critère obligatoire qui dépend de la description ou des données publiques est vérifié dès que l'information arrive, après l'étape 5 ou 7.

**Scout n'ouvre jamais la page d'un grand portail.** Une annonce reçue par alerte, extension ou copier-coller saute les étapes 3 et 9, et aucun lien d'un e-mail n'est suivi. L'utilisateur la complète par un nouvel envoi. Pour ces annonces, Scout ne connaît une baisse de prix que si une alerte la signale.

Chaque étape reprend là où elle s'est arrêtée. Une pause ou une coupure ne fait ni perdre ni traiter deux fois une annonce.

La lecture et la note ont leur propre rythme : Scout regarde chaque minute s'il reste une annonce à lire ou à noter, sans rien demander à Claude quand il n'y en a pas. Les plus récentes passent d'abord. Une annonce lue ne l'est de nouveau que si son texte change, ou si une information disparaît de sa fiche : la description la donne peut-être. Après trois questions sans réponse utilisable, Scout la laisse de côté et la montre sans phrase. Avant de compter une question pour rien, il en pose une autre sur une annonce inventée : si Claude n'y répond pas non plus, c'est lui qui est en panne, pas l'annonce. Et chaque lancement de Scout redonne une chance à celles qu'il a laissées de côté.

Les plans de site pèsent parfois plus de 10 Mo. Scout demande au site si le fichier a changé et, sinon, relit la copie gardée dans `data/cache/`. Safti et Orpi ne savent pas répondre à cette question : leurs fichiers sont repris en entier à chaque passage.

Quand une annonce est-elle partie ?

- **Absente de la liste du site**, après un relevé complet et réussi. Une panne, un fichier coupé, une liste qui perd la moitié de ses annonces en un jour ou dont Scout ne reconnaît plus les villes ne retirent rien.
- **Vendue, d'après sa propre page.** Beaucoup de sites laissent ces annonces dans leur liste. Parfois, aucune case ne le dit : c'est le texte qui commence par « VENDU » ou « Sous compromis ».
- **Introuvable** : sa page n'existe plus, ou mène ailleurs. Mais un site en panne répond la même chose partout. Scout n'y croit que si, dans le même passage, une autre page du site montre bien son annonce. Sinon, il garde l'annonce et redemande le lendemain.

Dans ces deux derniers cas, la page est crue une semaine, puis Scout la relit, car une vente échoue parfois.

Une fiche illisible ne bloque rien : l'annonce est montrée avec ce que dit son adresse. Cinq pages de suite sans aucune annonce, illisibles ou introuvables, et le site est noté « a changé ».

Un site a droit à 300 pages par jour. Un cinquième est gardé pour les nouveautés de la journée : lire le stock de départ d'une grande zone prend donc parfois plusieurs jours.

Un seul Scout travaille par dossier de données. Il tient un verrou du système tant qu'il tourne, et ce verrou disparaît avec lui, même après une coupure de courant. C'est aussi ce verrou qui dit à `scout status` et au tableau de bord si Scout est en marche : une boucle qui n'arrive plus à écrire dans sa base passerait sinon pour arrêtée. Si le dossier est déplacé ou remplacé pendant qu'elle tourne, la boucle s'arrête et l'explique.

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

- **Sans outil et sans contexte personnel.** Mode sûr, aucun outil, aucun serveur MCP, aucun réglage ni `CLAUDE.md` de l'utilisateur, dossier vide, aucune trace de session. Ni titre de session (`CLAUDE_CODE_DISABLE_TERMINAL_TITLE`) : pour en trouver un, Claude Code relirait chaque question en entier.
- **Avec un texte neutralisé.** Même sans outil, Claude Code prend un « / » en tête de question pour une commande et joint le fichier désigné par « @chemin ». Scout place donc une ligne fixe devant chaque texte et y remplace « @ » par « (at) ». Il coupe aussi les pièces jointes de Claude Code (`CLAUDE_CODE_DISABLE_ATTACHMENTS`) : chaque protection tient si l'autre lâche.
- **Avec des annonces bien séparées.** Chacune est placée entre deux lignes que son texte ne peut pas deviner. Claude se laissait pourtant prendre par une imitation, et ne lisait plus ce qui la suivait, « viager » compris : Scout remplace donc les suites de « = » d'une annonce, et celles des signes qui leur ressemblent. Il retire aussi les signes invisibles, qui coupent un mot ou cachent un message. Ce que Scout ajoute au-dessus d'une annonce a aussi sa ligne : sans elle, une annonce qui imitait cette note faisait parfois taire sa voisine.
- **Avec une réponse surveillée.** Claude Code ajoute de lui-même au contexte l'adresse e-mail du compte et le chemin du dossier de travail. Une annonce piégée peut donc demander à Claude de les recopier. Une citation absente du texte de l'annonce est donc refusée, avec l'information qu'elle devait prouver. Une citation qui dit autre chose l'est aussi : « 3 chambres » ne prouve pas quatre chambres, et « jardin » ne prouve pas qu'il n'y en a pas. Seule exception, le type de vente : quand la citation ne suffit pas à le dire, il devient « à vérifier » au lieu d'être oublié. La seule phrase que Claude écrit lui-même est refusée si elle contient un lien, une adresse, un numéro, même en toutes lettres, ou un chiffre que l'annonce ne donne pas. Elle l'est aussi si elle s'adresse au lecteur, ou lui demande de l'argent, un papier ou un mot de passe. Et si elle prête au bien un défaut dont rien ne parle : Claude a déjà dit « mitoyenne » d'une maison individuelle, parce que les autres maisons de la question l'étaient. Scout repose alors la question pour ce bien seul, une fois. Et le silence de Claude ne rassure jamais seul : si le texte dit « viager » ou « vendu loué », la vente reste « à vérifier ». Scout ne tire jamais d'une réponse une adresse, un lien ou un destinataire.
- **Essayé avec des annonces piégées.** `python -m tests.eval.injection` en montre une quarantaine, toutes inventées, au vrai Claude : aucune ne passe pour vraie. À refaire à chaque nouvelle version de Claude Code, d'un modèle ou d'une consigne.
- **Par lots.** Huit annonces par appel au plus, moins quand leurs textes sont longs : la consigne et la forme de la réponse font lire environ 4 500 tokens à Claude avant même la première annonce.
- **À un coût mesuré.** Les 24 et 25 décembre 2026, avec Haiku et de vraies annonces : environ 2 800 tokens pour lire une annonce (1 700 lus, 1 100 écrits), puis 1 800 pour résumer un bien (1 300 lus, 500 écrits), par lots de six. `python -m tests.eval.reading` refait la mesure de la lecture.
- **Avec un format imposé.** L'option `--json-schema` contraint la réponse, et Scout la vérifie à la réception : sa forme dans `scout/brain/schemas.py`, ses citations dans `scout/brain/proofs.py`, à l'aide des mots de `vocabulary.py` et des nombres de `figures.py`. Ce qui n'y répond pas est laissé de côté, sans perdre le reste.
- **Avec le modèle adapté.** Haiku lit les annonces et donne un avis sur les souhaits. Mesuré sur les mêmes annonces inventées, il se trompe aussi peu que Sonnet et pèse environ six fois moins sur l'abonnement. Sonnet comprend la phrase écrite dans « Ma recherche » : il répond plus vite, et quelqu'un attend. Un nom court suit les mises à jour de Claude.
- **Connexion vérifiée** par `claude auth status`, qui indique si l'utilisateur est connecté sans exposer de jeton.

La documentation annonce que `--bare`, qui ignore la connexion Claude.ai, deviendra le comportement par défaut de `claude -p`. Ce jour-là, la jauge manquera : Scout n'appellera plus Claude et demandera une mise à jour (essayé le 23 décembre 2026 avec cette option).

## Données

| Table | Contenu |
|---|---|
| `searches` | Recherches : nom, critères, niveaux, active ou non |
| `sources` | Réglage et état de chaque source : dernier passage, ce qui y était cherché, dernière erreur, pause après un refus |
| `listings` | Une ligne par annonce et par site : adresse, titre, description, adresses des photos, première et dernière vue, retrait |
| `captures` | Annonces envoyées par l'extension ou collées, en attente de lecture |
| `properties` | Un bien. Chaque annonce en reçoit un dès son enregistrement ; le regroupement en réunit plusieurs |
| `prices` | Historique des prix |
| `facts` | Un fait par critère, sa citation et son origine : champ de l'annonce, texte lu par Claude, expression reconnue dans le texte, adresse de la page, données publiques |
| `opinions` | Avis de Claude sur chaque souhait libre, avec les mots de l'annonce |
| `matches` | Résultat d'un bien pour une recherche : verdict, note, raisons, phrase de Claude |
| `decisions` | Choix de l'utilisateur : gardé, écarté et pourquoi, notes |
| `controls` | Demandes du tableau de bord à la boucle : pause, reprise (Scout repart aussitôt voir les sites), passage immédiat, recherche modifiée, essai de la boîte mail. Aucune ne lève l'arrêt à 80 % |
| `loop_state` | Dernier signe de vie de la boucle, pause en cours et son motif, heure de reprise, dernière jauge lue, réglages suivis |
| `runs` | Journal des passages : trouvées, nouvelles, ouvertes, erreurs |
| `requests` | Une ligne par requête : heure, site, adresse, réponse. Sert au rythme, au plafond quotidien et à la preuve |
| `brain_calls` | Appels à Claude : tâche, modèle, tokens |

`sources` et `requests` sont créées au jalon 2, `opinions` au jalon 4, `captures` au jalon 5, les autres au jalon 1.

Verdicts possibles : **retenue**, **à vérifier** (une information obligatoire manque), **écartée** avec son motif. Les annonces écartées restent consultables, pour repérer un critère trop strict.

Quand les critères changent, Scout recalcule les verdicts à partir des faits enregistrés. Il n'ouvre une page que si l'annonce avait été écartée sur sa seule adresse. Il ne rappelle Claude que pour ce qui est nouveau : un souhait libre ajouté, une annonce écartée avant d'avoir été lue, ou la phrase d'un bien auquel manque un critère souhaité qui vient de changer. Si la recherche regarde ailleurs ou plus loin, un passage part aussitôt.

## Tableau de bord

| Page | Contenu | Jalon |
|---|---|---|
| Nouveautés | Annonces à trier, avec les raisons. Le jour le plus récent d'abord et, dans chaque jour, les mieux notées. Trois onglets : nouvelles, déjà en ligne au premier passage, écartées par Scout | 3 et 4 |
| Suivi | Biens gardés : à contacter, visite prévue, visité, sans suite. Notes et baisses de prix | 3 |
| Ma recherche | Critères et niveaux, saisie par formulaire, puis par phrase | 3 et 4 |
| Sources | Activer, brancher les alertes e-mail, voir les pannes | 3 et 5 |
| État | Jauge Claude, ce que Scout en a pris, pause, dernier passage, journal | 3 et 4 |
| Ajouter | Coller une annonce, relier l'extension | 5 |
| Carte | Les annonces sur un fond de carte | 7 |

Pages en HTML, CSS et JavaScript sans étape de compilation : on modifie un fichier, on recharge. Une page est un cadre vide que son script remplit en interrogeant l'API. Les parts communes (couleurs, boutons, ligne d'un bien, textes) sont dans `base.css`, `base.js` et `estate.js`. Règles et vérifications : [design](design.md).

`scout demo` montre tout cela sans rien relever. La boucle, la base, les critères et les pages sont les vrais ; seuls les sites, leur accès, la jauge et les réponses de Claude sont inventés, et les photos dessinées. Les annonces suivent la recherche : n'importe quelle commune en reçoit. `scout demo --blank` commence sans recherche, comme au premier jour.

## Réglages techniques

`scout.yaml` est facultatif. Il se place dans le [dossier de Scout](installation.md#ce-qui-est-installé-et-où), à côté de `data`, et n'est lu qu'au lancement : après un changement, il faut relancer Scout. Valeurs par défaut :

```yaml
claude:
  five_hour_max_percent: 80
  weekly_max_percent: 80
  reading_model: haiku               # lit les annonces
  scoring_model: haiku               # donne un avis sur les souhaits
  sentence_model: sonnet             # comprend la phrase écrite dans « Ma recherche »
search:
  interval_minutes: 120
  mailbox_minutes: 10                # sert au jalon 5
  seconds_between_requests: 3        # par site
  max_pages_per_source_per_day: 300
dashboard:
  port: 5757
```

## Sécurité et vie privée

- **Tableau de bord fermé.** Il n'écoute que sur `127.0.0.1` et exige une clé, gardée dans un fichier que seul l'utilisateur peut lire. `scout dashboard` ouvre le navigateur avec un ticket valable une fois, cinq minutes, que la page échange contre la clé. Pas de cookie : un navigateur l'enverrait à tout programme de l'ordinateur. Une requête venue d'un autre site est refusée.
- **Pages sans code étranger.** Rien n'est chargé d'ailleurs, sauf les photos. Une annonce ne peut pas glisser de code : ses textes sont affichés comme des textes, et le navigateur refuse tout le reste.
- **Textes non fiables.** Une annonce ou un e-mail peut contenir des consignes destinées à l'IA. Claude n'a aucun outil, et sa réponse ne déclenche aucune action.
- **Réseau surveillé.** Une seule porte vers les sites, `scout/search/fetch.py`, qui applique toutes les [règles de collecte](sources.md#règles-que-le-code-impose-à-toutes-les-sources). Elle ne sort jamais du site demandé et ne mène jamais au réseau local de l'utilisateur.
- **Boîte mail dédiée** (jalon 5). Scout ne lira qu'une adresse réservée aux alertes, sans rien modifier ni supprimer. Le mot de passe ira dans le trousseau du système, jamais en base ni dans les journaux ([détails](sources.md#alertes-e-mail-et-accès-à-la-messagerie)).
- **Coordonnées retirées.** Téléphones et e-mails sont effacés avant tout enregistrement, dans les descriptions, dans ce que l'extension envoie et jusque dans les journaux de Scout. Un nom cité dans une description peut y rester.
- **Ce qui sort de la machine.** Une adresse tapée dans « Ma recherche » va à l'IGN, sur un clic. Les sites consultés voient quelles annonces Scout ouvre, donc la zone recherchée. Les textes des annonces, vos souhaits, vos critères et la phrase que vous écrivez vont à Claude, avec votre abonnement. De vos critères de lieu et de budget, il apprend seulement si un bien les remplit : ni l'endroit, ni un montant. Plus tard, la zone ira à OpenStreetMap (jalon 6) et l'adresse d'un trajet à l'IGN (jalon 7).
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
├── AGENTS.md             guide pour les assistants IA : installer Scout, y contribuer
├── scout/
│   ├── cli.py            commandes
│   ├── demo.py           démonstration sur des annonces inventées
│   ├── demo_claude.py    leurs lectures, inventées elles aussi
│   ├── demo_photos.py    leurs photos, dessinées
│   ├── core/             vocabulaire commun
│   ├── store/            base SQLite
│   ├── brain/            Claude et garde-fou
│   ├── search/           moitié « recherche »
│   │   ├── steps/        étapes d'un passage
│   │   ├── sources/      un fichier par site
│   │   ├── mail/         un lecteur d'alerte par portail (jalon 5)
│   │   ├── local/        agences locales (jalon 6)
│   │   └── enrich/       données publiques (jalon 7)
│   ├── dashboard/        moitié « présentation »
│   │   ├── api/          routes locales
│   │   └── static/       HTML, CSS, JavaScript
│   └── prompts/          consignes envoyées à Claude
├── extension/            extension de navigateur (jalon 5)
├── packaging/            installeurs (jalon 8)
├── tests/
│   ├── eval/             mesurer comment Claude lit, sur de vraies annonces gardées chez soi
│   └── fixtures/         annonces inventées
├── tools/                outils du projet : mise à jour du fichier des communes
├── docs/                 installation, cadrage, critères, sources, architecture, design, jalons
└── data/                 base, copies des plans de site et journaux (ignoré par git)
```
