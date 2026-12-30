# Architecture

Validée le 23 décembre 2026. Le socle, la collecte, le tableau de bord, la lecture par Claude, les grands portails et la couverture élargie (jalons 1 à 6) sont écrits. Ce qui porte le numéro d'un autre jalon reste à faire et peut encore bouger.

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
| `scout/core` | Critères, annonce, bien, réglages, emplacements des fichiers, verrou, communes et distances, retrait des coordonnées, trousseau, grands portails et sites fermés. Aucun accès au réseau | Rien de Scout |
| `scout/store` | Schéma, migrations, lectures et écritures | `core` |
| `scout/brain` | Commande `claude`, jauge, format et contrôle des réponses | `core`, `store` |
| `scout/search` | Boucle, étapes, sources, agences locales, regroupement, alertes e-mail, envois de l'utilisateur, données publiques | `core`, `store`, `brain`, `notify` |
| `scout/dashboard` | API locale, pages, réception de ce que l'utilisateur envoie | `core`, `store`, `brain`, `notify` |
| `scout/extension/` | Extension du navigateur : envoie à Scout, d'un clic, la page affichée. Aucun code Python | Rien |
| `scout/notify.py` | Affiche quelques mots à l'écran, avec le programme prévu par chaque système | `core` |
| `scout/start.py` | Lance les deux moitiés en arrière-plan, relance celle qui tombe, les arrête | `core` |
| `scout/cli.py`, `scout/demo/` | Commandes et démonstration : lancent une moitié ou l'autre | Tout |

Ce découpage sert aussi à travailler à plusieurs : chaque jalon se divise en lots qui ne touchent pas aux mêmes fichiers ([jalons](roadmap.md)).

## La boucle de recherche

| Étape | Ce qui se passe | Claude |
|---|---|---|
| 1. Relever | Toutes les sources en parallèle. Chacune donne ses annonces en ligne : adresse, identifiant, indices | Non |
| 2. Trier | On écarte ce que l'adresse suffit à exclure : ville, type | Non |
| 3. Ouvrir | On ouvre les fiches jamais vues, lentement, et on lit leurs champs : prix, surface, pièces | Non |
| 4. Filtrer | On applique les critères obligatoires déjà vérifiables, avec le motif d'exclusion | Non |
| 5. Lire | Claude lit la description des annonces restantes, pour ce qui manque. Chaque information vient avec la phrase qui la prouve | **Oui** |
| 6. Regrouper | Le même bien vendu par plusieurs agences devient une seule fiche | Rarement, en cas de doute |
| 7. Enrichir | On demande aux services publics les ventes passées et les risques autour des biens qui restent, et d'où l'on arrive à temps aux adresses de la recherche | Non |
| 8. Noter | Claude donne son avis sur les souhaits libres et résume le bien en une phrase. Scout calcule la [note](criteres.md#la-note) | **Oui** |
| 9. Suivre | On relit les annonces retenues, une fois par jour au plus : baisse de prix, retrait. Et une fois par semaine, celles que seul leur prix écarte, de 10 % au plus : ce sont les prochaines à baisser. De même, celles que l'utilisateur a écartées comme trop chères | Non |

Six tâches font ce travail côte à côte, chacune à son rythme :

- **les réseaux**, toutes les deux heures : étapes 1 à 4, 6 et 9 ;
- **les agences locales**, dix sites à la fois, chacun visité deux fois par jour : les mêmes étapes ;
- **la boîte des alertes**, toutes les dix minutes, si l'utilisateur en a branché une ;
- **les envois**, dès qu'il y en a un : la page transmise par l'extension, le texte collé ;
- **les données publiques**, dès qu'une recherche reçoit un trajet, sinon tous les quarts d'heure : étape 7 ;
- **la lecture par Claude**, dès qu'une annonce l'attend : étapes 5 et 8, et les doutes de l'étape 6.

Une annonce hors budget est écartée à l'étape 4 : elle ne consomme rien. Un critère obligatoire qui dépend de la description ou des données publiques est vérifié dès que l'information arrive, après l'étape 5 ou 7.

**Scout n'ouvre jamais la page d'un grand portail.** La porte vers les sites refuse leur adresse avant toute requête, comme celle des réseaux dont les conditions interdisent la collecte (liste dans `scout/search/closed.py`). Une annonce reçue par alerte, extension ou copier-coller saute les étapes 3 et 9, et aucun lien d'un e-mail n'est suivi. L'utilisateur la complète par un nouvel envoi. Pour ces annonces, Scout ne connaît une baisse de prix que si une alerte la signale. Une alerte peut aussi faire revenir un bien dit vendu, une semaine plus tard. Seule exception : une page envoyée depuis un réseau ou une agence que Scout lit, ou qu'il se met à lire plus tard. Son annonce suit alors le chemin des autres, dès que la liste du site la montre.

Chaque étape reprend là où elle s'est arrêtée. Une pause ou une coupure ne fait ni perdre ni traiter deux fois une annonce.

Scout regarde toutes les vingt secondes s'il reste une annonce à lire ou à noter, sans rien demander à Claude quand il n'y en a pas. Les plus récentes passent d'abord. Une annonce lue ne l'est de nouveau que si son texte change, ou si une information disparaît de sa fiche : la description la donne peut-être. Après trois questions sans réponse utilisable, Scout la laisse de côté et la montre sans phrase. Avant de compter une question pour rien, il en pose une autre sur une annonce inventée : si Claude n'y répond pas non plus, c'est lui qui est en panne, pas l'annonce. Et chaque lancement de Scout redonne une chance à celles qu'il a laissées de côté.

Les plans de site pèsent parfois plus de 10 Mo. Scout demande au site si le fichier a changé et, sinon, relit la copie gardée dans `data/cache/`. Safti et Orpi ne savent pas répondre à cette question : leurs fichiers sont repris en entier à chaque passage.

Quand une annonce est-elle partie ?

- **Absente de la liste du site** deux fois de suite, après des relevés complets et réussis. Une panne, un fichier coupé, une liste qui perd la moitié de ses annonces en un jour ou dont Scout ne reconnaît plus les villes ne retirent rien.
- **Vendue, d'après sa propre page.** Beaucoup de sites laissent ces annonces dans leur liste. Parfois, aucune case ne le dit : c'est le texte qui commence par « VENDU » ou « Sous compromis ».
- **Introuvable** : sa page n'existe plus, ou mène ailleurs. Mais un site en panne répond la même chose partout. Scout n'y croit que si, dans le même passage, une autre page du site montre bien son annonce. Faute d'en avoir ouvert une, il redemande jusqu'à trois pages déjà lues. Si aucune ne répond comme avant, il garde l'annonce et réessaie le lendemain. Et il ne croit jamais une page introuvable du premier coup : un site détourne parfois, pour un moment, celle d'un bien encore en vente. Scout la redemande le lendemain. D'ici là, un bien déjà lu reste affiché, et un bien jamais ouvert est mis de côté : rien ne prouve encore qu'il est à vendre.

Dans ces deux derniers cas, la page est crue une semaine, puis Scout la relit, car une vente échoue parfois. Un bien déjà vendu la première fois que Scout l'ouvre attend un mois.

Et quand un site ne laisse plus Scout voir sa liste, parce qu'il le refuse, change ou n'est plus suivi, ses annonces sont **perdues de vue** au bout d'un mois. Scout ne dit pas qu'elles sont vendues : il dit qu'il n'en sait plus rien. Un ordinateur resté éteint n'y suffit pas : il faut aussi que Scout ait travaillé sept jours depuis.

La page d'une location, d'un garage, d'un local, d'un immeuble de bureaux ou de commerces sans logement, ou d'un programme neuf n'est pas celle d'un bien à vendre : l'annonce n'est jamais montrée.

Une fiche illisible ne bloque rien : l'annonce est montrée avec ce que dit son adresse. Une fiche qui ne répond pas passe après les autres. Cinq pages de suite sans aucune annonce, illisibles ou introuvables, et le site est noté « a changé ».

Un site a droit à 300 pages par jour. Un cinquième est gardé pour les nouveautés de la journée : lire le stock de départ d'une grande zone prend donc parfois plusieurs jours. Les listes affichées page par page comptent aussi, pour moitié au plus. Passé cette moitié, Scout ne commence plus de liste, mais finit celle en cours. Une liste remise au lendemain n'empêche pas d'ouvrir les annonces déjà trouvées.

Un seul Scout travaille par dossier de données. Il tient un verrou du système tant qu'il tourne, et ce verrou disparaît avec lui, même après une coupure de courant. C'est aussi ce verrou qui dit à `scout status` et au tableau de bord si Scout est en marche : une boucle qui n'arrive plus à écrire dans sa base passerait sinon pour arrêtée. Si le dossier est déplacé ou remplacé pendant qu'elle tourne, la boucle s'arrête et l'explique.

## Le même bien sur plusieurs sites

Un bien vendu par trois agences a trois annonces. Scout n'en fait qu'une fiche : on ne le trie qu'une fois.

1. **Des règles comparent** l'annonce à celles de la même commune, et des communes voisines quand le terrain est le même. Chaque point commun est pesé : surface, terrain, prix, année, classes énergie et climat, détails du texte. Plus une commune est grande, plus deux biens différents s'y ressemblent par hasard. Parmi les paires d'annonces d'une commune de 9 000 habitants, une sur cent parle du même bien ; dans une ville de 90 000 habitants, une sur mille. Scout y demande donc plus de ressemblance.
2. **Se ressembler ne suffit pas.** Les maisons d'un même lotissement ont la même surface, le même terrain et la même année. Pour réunir deux annonces, il faut en plus une preuve, que des voisines n'auraient pas en commun, et que rien ne la démente : quand l'une donne 400 m² de terrain et l'autre 900 m², aucune preuve ne suffit. Seule une maison ancienne peut s'en passer, si beaucoup d'indices moins rares s'additionnent. « Ancienne » : bâtie avant 2010 ou, faute d'année, classée de C à G par son DPE. Cela vaut aussi pour un immeuble.
3. **Dans le doute, Claude lit les deux annonces** et répond : même bien, bien différent, ou impossible à dire. Pour deux biens, il ne reçoit qu'une question, sur les deux annonces qui se ressemblent le plus. Il hésite souvent et se trompe rarement. Mesuré en décembre 2026 avec Haiku, sur des paires inventées pour être difficiles : 26 biens identiques reconnus sur 63 questions, aucune erreur sur 138 questions à propos de biens différents (`python -m tests.eval.comparing`). La taille du garage ou de la cuisine et le nombre de lots de la copropriété ne suffisent pas à dire « bien différent » : chaque agence les mesure et les compte à sa façon, et sur de vraies annonces, Claude s'y trompait.
4. **Un doute qui reste laisse deux fiches.** Voir deux fois un bien coûte moins que d'en cacher un.

| Point commun | Est-ce une preuve ? |
|---|---|
| Au moins 60 % des suites de cinq mots, entre deux sites | Oui, sauf si les chiffres se contredisent : une agence recopie parfois son texte d'une maison à la voisine. D'un site à l'autre, les phrases toutes faites n'en font jamais plus de la moitié |
| Mêmes dépenses d'énergie estimées, entre deux sites | Oui : ces deux chiffres viennent d'un seul diagnostic |
| Même terrain au mètre près, à partir de 600 m² | Oui, sauf un chiffre rond comme 1 000 m² |
| Même prix à l'euro près | Oui, si tout le reste concorde : des maisons jumelles se vendent parfois au même prix |
| Même surface au dixième de mètre, même terrain de 150 à 600 m², mêmes mesures de pièces | Oui pour une maison ancienne. Non pour un appartement ou une maison récente : leurs voisins ont les mêmes |
| Même terrain de moins de 150 m², même chambre de 12 m² | Non : trop de biens ont les mêmes |
| Prix proches, même nombre de pièces ou de chambres | Non |

Sur un même site, deux annonces sont d'abord deux biens : une agence recopie ses phrases et ses chiffres d'un logement au suivant. Scout y demande donc plus de ressemblance. Et tant qu'elles sont en vente en même temps, ressembler toutes les deux à une troisième annonce ne suffit pas à les réunir. Une annonce qui ne manque qu'à un relevé compte encore comme en vente. Une fois la première vraiment partie, l'agence a peut-être remis le même bien sous un nouveau numéro : Scout compare la seconde à nouveau.

Les règles ne réunissent jamais deux terrains : ceux d'un même champ ont la même taille et le même prix. Dans un programme neuf ou une résidence gérée, des dizaines de logements se vendent avec le même texte : Scout n'y réunit rien, et n'interroge pas Claude, qui ne les distinguerait pas non plus.

Ces poids viennent de 5 600 vraies annonces de trois zones, et de 330 paires lues une par une, en décembre 2026. Les règles y réunissent 134 paires : relues elles aussi, aucune ne l'est à tort. Un contrôle plus sévère compare des biens forcément différents, pris dans deux départements, comme s'ils étaient voisins : 25 paires sur 608 000 seraient réunies. Rapporté à de vraies communes, cela annonce un peu moins d'une erreur pour cent biens réunis. Puis Claude a relu à l'aveugle les 125 biens réunis, mêlés à 45 paires qui se ressemblent sans être le même bien : il a repéré les 45 fausses, confirmé 124 biens, et laissé le dernier en suspens, faute de description sur l'une des deux annonces. `scout/search/group.py` dit d'où vient chaque nombre. En changer un se mesure d'abord sur de vraies paires.

L'utilisateur a toujours le dernier mot : « Séparer » et « Réunir », sur la fiche, défont et refont un regroupement, et ni les règles ni Claude n'y reviennent. « Réunir » reste sur les deux fiches : une annonce séparée par erreur se remet des jours plus tard. Aucun choix déjà fait n'est perdu : une annonce qui rejoint un bien gardé ou écarté suit ce choix, et deux biens déjà triés chacun de leur côté ne sont jamais réunis d'office. Une page restée ouverte pendant un regroupement ne peut pas remplacer un choix fait depuis : Scout le refuse, et montre où est passé le bien.

Claude seul ne met jamais une annonce derrière un bien dont l'utilisateur ne veut plus : une erreur la lui cacherait. Les règles, elles, le font, parce qu'elles exigent des preuves.

La plus ancienne annonce d'un bien le représente. Si elle s'en va, la suivante prend sa place : l'adresse de la fiche et le choix de l'utilisateur restent. Et la phrase de Claude ne vaut que pour les annonces qu'il a lues : si l'une d'elles arrive, part ou change pendant qu'il répond, Scout repose la question.

Limites connues : un appartement ou une maison récente remis en ligne par la même agence reste souvent sur deux fiches, faute de preuve : la page « Baisses » pose alors la question. Un agent publie parfois un bien sous une commune voisine de la vraie : seul le texte la nomme. Enfin, une vente aux enchères ou un viager n'affiche pas ce que le bien coûtera : dès que Scout le sait, il ne le rapproche plus d'aucune autre annonce. Un rapprochement fait avant, quand seul le texte le disait, reste.

## Les baisses de prix

Une agence baisse son prix, retire l'annonce puis la remet sous un autre numéro, ou une concurrente demande moins pour le même bien. Dans les trois cas, le bien coûte moins qu'avant. Scout suit donc le prix du bien, pas celui d'une annonce.

1. **Une seule histoire par bien** (`scout/core/price_story.py`) : les prix de toutes ses annonces, retirées comprises, dans l'ordre où Scout les a vus. Deux agences qui vendent en même temps n'ont pas les mêmes honoraires : un écart de moins de 1 % entre elles, ou de moins de 1 000 €, n'est pas une baisse.
2. **Une baisse vaut au moins 1 000 €** et tient encore : si le prix remonte, elle disparaît. Trois prix plus bas n'en sont pas une :
   - un prix que le bien a déjà eu. Un site qui l'affiche tantôt avec ses honoraires, tantôt sans, sonnerait sinon un jour sur deux ;
   - un prix de moins de la moitié du précédent : il manque un chiffre. Scout l'ignore s'il est corrigé ensuite, sinon l'histoire du bien repart de là ;
   - celui d'une annonce déjà en ligne quand Scout a découvert son site : elle a toujours été là.
3. **Quels biens** : ceux à trier, ceux que l'utilisateur garde, et ceux qu'il a écartés parce que trop chers. Ces derniers ne reviennent que s'ils coûtent au moins 1 000 € de moins que le jour du refus : « Toujours trop cher » les refuse au nouveau prix. Les autres biens écartés ne reviennent jamais.
4. **Une baisse est nouvelle jusqu'à ce que la page « Baisses » l'ait montrée.** Le menu en donne le nombre. Une page ouverte dans un onglet caché n'a rien montré.

**Remis en vente, mais est-ce le même bien ?** Quand les [règles](#le-même-bien-sur-plusieurs-sites) en sont sûres, tout est déjà sur une fiche. Sinon, Scout le demande, à deux conditions : la seconde annonce est arrivée après le départ de la première, et elle coûte au moins 1 000 € de moins. Quand elles viennent de la même agence, il les compare sans tenir compte du prix, puisque c'est lui qui a changé. L'utilisateur répond d'un clic, et sa réponse vaut pour toujours, même quand une troisième annonce du bien arrive.

Mesuré en décembre 2026 sur les vraies annonces de deux zones, en les remettant en vente 6 % moins cher sous un autre numéro. Avec le même texte, 46 essais : 35 reconnues, 11 questions, aucune oubliée. Avec un texte réécrit, 46 essais : 14 reconnues, 28 questions, 4 oubliées. À l'inverse, si toutes les autres annonces d'une agence partaient d'un coup, une annonce sur cent environ ferait poser une question pour rien.

Sur la fiche, « Pour négocier » rassemble ce que Scout sait : chaque prix et sa date, la baisse totale, depuis quand le bien est en vente, s'il a été remis en vente, et l'écart avec les ventes de la commune quand le bien est plus cher qu'elles. Ce sont des faits : Scout ne dit jamais ce que le vendeur accepterait.

Limite : Scout ne connaît que les prix vus depuis son installation. Pour Leboncoin, SeLoger, Bien'ici et PAP, il ne voit que ceux des alertes et des pages envoyées.

## Les agences locales

Personne ne peut écrire un lecteur pour chacune des milliers d'agences du pays. Scout s'en occupe en trois temps.

1. **Trouver.** L'annuaire `scout/search/local/agencies.csv` est livré avec Scout. Il vient d'OpenStreetMap et compte 3 719 sites. Scout suit ceux dont un bureau est à 15 km au plus d'une commune cherchée, 300 au plus. Il le lit sur l'ordinateur de l'utilisateur : personne n'apprend où il cherche.
2. **Vérifier qu'il en a le droit.** Scout ouvre l'accueil, puis toutes les pages de conditions qu'il annonce, cinq au plus. Une phrase contre les robots, l'extraction ou la copie de la base de données ferme le site, et le tableau de bord la cite. Des mentions introuvables le ferment aussi, comme une page annoncée mais illisible : interdite aux robots, en PDF, en anglais, ou vide sans ses scripts. Un lien mort n'annonce rien.
3. **Trouver comment lire.** Le premier lecteur qui reconnaît le site s'en charge : un par logiciel courant, puis un dernier, pour tous les autres. Celui-là cherche dans le plan du site, sinon dans ses listes, les adresses bâties sur le même modèle, et en ouvre dix au plus pour s'assurer que ce sont des biens à vendre.

| Ce que Scout a trouvé | Il y retourne |
|---|---|
| Site lu | Deux fois par jour, comme celui d'un réseau |
| Rien à vendre, ou rien que Scout sache lire | Au bout d'une semaine |
| Site muet, mentions introuvables ou illisibles | Au bout d'une semaine |
| Refus ou clause | Au bout d'un mois |
| Site refait, que Scout ne comprend plus | Dès le lendemain |

Les conditions d'un site lu sont relues chaque mois. Si Scout ne les trouve plus, il lit encore le site une semaine, puis le ferme si elles manquent toujours.

L'utilisateur peut éteindre une agence, ou toutes d'un coup : Scout s'arrête à la requête suivante.

## Ce que l'utilisateur transmet

Trois entrées complètent le relevé des sites, surtout pour les grands portails.

| Entrée | Chemin |
|---|---|
| Alerte e-mail | La boucle lit la boîte dédiée toutes les dix minutes, sans rien y modifier, et en tire des annonces |
| Extension de navigateur | L'utilisateur clique. L'extension envoie la page affichée au tableau de bord, qui la dépose dans la base |
| Copier-coller | Même chemin que l'extension, depuis la page « Ajouter une annonce » |

Le tableau de bord retire téléphones et e-mails, puis dépose. C'est la boucle qui lit et note, en une minute environ, sans attendre le passage suivant. Pendant une pause due à l'abonnement, l'annonce attend la reprise. Elle vaut au jour où l'utilisateur l'a envoyée : si une alerte plus récente donne un autre prix, c'est elle que Scout croit, dans quelque ordre qu'il les lise.

Des règles lisent d'abord ce qui arrive : les mêmes pour toutes les pages, qui reconnaissent une annonce sur n'importe quel site. Si Scout a déjà lu cette annonce sur le site d'un réseau ou d'une agence, il ne prend de la page que le prix, car le lecteur de ce site en sait plus. Ce qu'aucune règle ne comprend est donné à Claude, à deux conditions. La première : le site n'a pas demandé qu'une IA laisse ses textes de côté. Scout ne le sait que des sites qu'il lit lui-même. La seconde : la page a tout d'une annonce, c'est-à-dire un prix, une taille et un mot de vente. Un clic au mauvais moment envoie parfois la page d'une banque ou d'un assureur : il y manque presque toujours l'un des trois, et personne ne la lit. Celle d'une messagerie est refusée d'après son adresse. Pour un texte collé à la main, ou à l'adresse d'une annonce que Scout sait reconnaître, l'erreur est peu probable : un prix et une taille suffisent. Quand personne n'y arrive, la page « Ajouter une annonce » dit pourquoi, et quoi faire. Une fois l'annonce lue, la page reçue est effacée : seuls restent les faits et la description. D'une page que Scout n'a pas gardée, il reste trente jours le titre, l'adresse et la raison.

Deux biens peuvent arriver de la même adresse : des sites n'en ont qu'une pour toute leur liste. Quand l'adresse nomme une seule annonce, il n'y a pas de doute. Sinon, Scout compare la commune, le type de bien, la surface, le prix et le texte. C'est le même : sa fiche est mise à jour. C'en est un autre : il a la sienne. Il compare de la même façon une page et une alerte dont les liens cachent le numéro de l'annonce. Si le prix a changé entre les deux, le bien reste sur deux fiches, que l'utilisateur peut réunir.

Beaucoup de pages gardent une fenêtre fermée, « Cette annonce n'est plus disponible », pour le jour de la vente. L'extension connaît les styles de la page, et marque ce que personne ne voit. Ces mots-là ne font retirer aucun bien, et Claude ne les reçoit pas. Il ne reçoit pas non plus le haut du site, où figure parfois le nom de la personne connectée.

Un bien reçu ainsi peut être hors de la zone cherchée, ou d'un type que personne ne cherche. Scout le garde, mais ne le met dans aucune liste à trier. Sa fiche dit pourquoi, et l'utilisateur peut le garder dans son suivi.

### Les alertes

1. **Regarder l'enveloppe.** De chaque message, Scout ne demande d'abord que l'expéditeur, la date et la taille. Seuls ceux des grands portails sont ouverts : les autres ne sont jamais lus.
2. **Découper.** Une alerte montre plusieurs biens. Scout la coupe en annonces d'après ses liens, sans jamais en suivre un seul. Un lien n'est gardé que s'il mène au portail : n'importe qui peut écrire à cette adresse et se faire passer pour lui. Ce découpage n'est jamais sûr pour toujours, car un site change ses messages quand il veut : si un lien mène à une annonce qui n'est dans aucun morceau, Scout la compte, et la page « Sources » le dit.
3. **Lire.** Le prix, la surface, la ville : des règles les trouvent le plus souvent. Dès qu'une ligne laisse un doute, elles ne devinent pas : Claude lit ces quelques lignes, et compte d'abord les biens qu'elles proposent. Aucun, c'est une publicité, un programme neuf ou le rappel de la recherche : rien ne manque. Plusieurs, ou des mots incompréhensibles : Scout le dit à l'utilisateur au lieu d'en inventer un. Quelques lignes qui montrent plusieurs prix et disent « sous compromis » ne font retirer aucun bien : rien n'y dit duquel il s'agit. Un bien « prix sur demande », ou dont l'alerte n'écrit aucun prix, est montré quand même, son prix « non précisé ». Et un type de vente que l'alerte nomme sans que personne ne l'ait lu, « viager » ou « vendu loué », reste « à vérifier » : le bouquet d'un viager passerait sinon pour le prix du bien. Une alerte cite parfois une phrase ou deux de l'annonce : elles deviennent sa description, et Claude y cherche ce qu'elle dit du jardin, du garage ou de l'étage. Pour le reste, l'annonce n'a pas de note, et ce qui manque est « à vérifier » : quelques lignes ne disent pas tout.
4. **Dater.** Une annonce vaut au jour où l'alerte est partie, et non au jour où Scout la lit. Les alertes de plus de trente jours sont laissées de côté.
5. **Croire avec mesure.** Une alerte peut être fausse, et elle est toujours plus courte que l'annonce. D'une annonce que Scout a déjà, elle ne change que le prix. Et quand elle rejoint un bien dont Scout a lu la page, ce que dit la page l'emporte : un type de vente que seule l'alerte donne devient « à vérifier ».

Scout retient jusqu'où il a lu. Une coupure ne fait ni perdre ni relire une alerte. Un mot de passe refusé n'est pas réessayé : à force d'essais, la messagerie bloquerait le compte. Scout attend que l'utilisateur en saisisse un autre. Un serveur muet, lui, est rappelé au passage suivant. Un message abîmé, que la messagerie n'arrive pas à donner, est redemandé à cinq passages, puis compté : la page « Sources » dit alors d'ouvrir la boîte. Il en va de même d'un message qui ferait tomber Scout : l'essai est compté avant de l'ouvrir, et non après. Enfin, Scout ne lit pas plus de 100 alertes ni de 300 annonces par site et par jour. Aucun portail n'en envoie autant : au-delà, quelqu'un inonde la boîte, et c'est l'abonnement Claude de l'utilisateur qui paierait. Le reste est compté lui aussi. Les annonces qui attendent Claude sont oubliées au bout de trente jours, ou quand l'utilisateur change de boîte.

### L'extension

- Elle n'agit qu'au clic de l'utilisateur et ne lit que l'onglet affiché. Elle n'ouvre, ne fait défiler et ne recharge aucune page.
- Elle ne demande pas d'accès permanent aux sites visités : le navigateur lui prête l'onglet au moment du clic (`activeTab`), et le lui reprend ensuite.
- Elle se relie à Scout sans code à recopier : un clic sur son icône, depuis une page du tableau de bord. La page demande alors un jeton pour ce navigateur, avec sa propre clé, que l'extension ne voit jamais. Ce jeton ne permet que de déposer une page. La base n'en garde que l'empreinte, et l'utilisateur peut délier un navigateur d'un clic. L'extension se tire aussi un nom au hasard, une fois pour toutes : reliée de nouveau, elle reprend sa place au lieu d'en prendre une deuxième.
- Avant chaque envoi, elle s'assure que c'est bien Scout qui écoute. Elle tire un nombre au hasard, et Scout doit répondre avec une preuve (HMAC-SHA256) faite de ce nombre, de l'adresse du serveur et de l'empreinte du jeton. Un programme qui a pris la place de Scout n'a pas cette empreinte : il ne reçoit ni la page ni le jeton. Il lui faudrait une copie de la base, où se trouve déjà tout ce que Scout garde. Interroger le vrai Scout à un autre port ne l'aide pas non plus, puisque l'adresse est dans la preuve.
- Le serveur n'accepte d'elle que deux adresses : `POST /api/proofs`, pour cette preuve, et `POST /api/pages`. Il refuse toute autre origine, et contrôle le jeton avant de lire la page.
- Le même code sert à Chrome et à Firefox (essayé avec Firefox 162 le 29 décembre 2026). Seul le manifeste change, et `tools/pack_extension.py` l'écrit pour chaque boutique ([comment la publier](boutiques.md)). Firefox ne laisse pas une page attendre une promesse de l'extension : ce que deux clics partagent reste donc du côté de l'extension.
- Limite : un programme installé sur l'ordinateur peut imiter toute une page de Scout. Si l'utilisateur y clique sur l'icône, l'extension se relie à lui.

Chrome limite depuis la version 142 [l'accès des pages aux adresses locales](https://developer.chrome.com/blog/local-network-access). Essayé le 26 décembre 2026 avec Chrome 159 : la même adresse est fermée à une page d'un site public, et ouverte à l'extension, sans question ni réglage.

## Les données publiques

Trois services de l'État, gratuits et sans compte. Chacun se coupe dans « Sources ».

| Service | Ce que Scout demande | Valable |
|---|---|---|
| Trajets, IGN | D'où l'on arrive à une adresse en 5 minutes, en 10, en 15, jusqu'à 3 heures : 18 contours par adresse | Un an |
| Prix du marché, ventes DVF sur data.gouv.fr | Les ventes récentes dans la commune | Un mois |
| Risques, Géorisques | Inondation, sols argileux et sols pollués, à cent mètres près autour du bien, ou dans sa commune | Six mois |

- **Pour les biens qui comptent.** Ceux que l'utilisateur suit, que Scout retient ou qu'il laisse vérifier. Jamais pour les milliers qu'il écarte.
- **Une réponse sert à tous.** Elle est gardée par commune, par lieu ou par adresse : un second bien au même endroit ne demande rien de plus.
- **Les trajets se calculent ici.** L'IGN dessine les contours, une fois. Scout cherche ensuite dans lesquels tombe chaque bien, sans rien envoyer.
- **Une recherche peut attendre.** Quand seuls des trajets obligatoires disent où chercher, Scout ne visite aucun site avant d'avoir leurs contours, soit une minute environ par adresse. Il le dit. Les trajets n'attendent aucun autre service.
- **Une panne n'efface rien.** Ce que le service a déjà donné reste. Un service qui se dit fermé est redemandé quatre fois, en un peu plus d'une minute : fin décembre 2026, Géorisques l'a dit à une demande sur deux, quelques secondes à chaque fois. S'il échoue encore, Scout le laisse une heure, puis réessaie. Et s'il ne répond qu'à force d'insister, Scout s'arrête après cinq minutes d'attente en tout : le reste est pour le quart d'heure suivant. En attendant, le critère est « à vérifier » et la fiche dit pourquoi.
- **La même porte que pour les annonces.** Trois secondes entre deux requêtes, arrêt au premier refus, une ligne par requête dans le journal.
- **Une question ne bloque pas les autres.** Celle qui fait échouer un service passe après toutes les autres. S'il échoue encore à la même, alors qu'il répond aux autres, elle attend une semaine et le service n'est pas dit en panne.

Géorisques répond pour l'adresse et pour la commune. Le mot de la commune ne vaut pour un bien que si le risque est cartographié commune par commune : séisme, radon. Voici ce que Scout conclut des trois risques qu'une recherche peut exclure. Un doute n'écarte jamais un bien.

| Risque | Conforme | Non conforme | À vérifier |
|---|---|---|---|
| Inondation, submersion marine comprise | Aucun risque connu à cet endroit | Risque connu à cet endroit | Risque faible, ou connu ailleurs dans la commune |
| Sols argileux | Aucun risque, ou un risque faible : la loi demande une étude du sol à partir du niveau moyen | Risque moyen ou fort | Risque connu ailleurs dans la commune |
| Sols pollués | Aucun site recensé autour | Jamais : le rapport compte des sites voisins, il ne dit rien du terrain lui-même | Au moins un site recensé autour |

La fiche montre aussi les autres risques présents, et mène au rapport complet de l'État.

Chaque service a son fichier dans `scout/search/enrich/`, qui dit quoi demander et comment lire la réponse. L'étape `enriching` fait le reste : quand demander, quand redemander, quoi garder.

## Claude et le garde-fou

Claude compte ce qu'un abonné consomme de deux façons : par tranche de 5 heures, et par semaine. Scout s'arrête au pourcentage que l'utilisateur choisit pour chacune dans « État », de 10 à 95 %. Sans choix, 80 % pour les deux (décisions D3, D16 et D31).

### Lire la jauge

Scout demande sa consommation à la commande officielle :

```
claude -p "/usage" --output-format stream-json --verbose --safe-mode \
  --setting-sources "" --tools "" --strict-mcp-config --no-session-persistence
```

Essais du 23 décembre 2026 avec Claude Code 2.1.332 : réponse en une à deux secondes, 0 token consommé. Chaque ligne de la réponse est un objet JSON, et l'un d'eux porte un rapport, `usage_report`. Scout y lit une ligne par limite, avec son pourcentage et son heure de remise à zéro : `session` pour la fenêtre de 5 heures, `weekly_all` pour la semaine, `weekly_scoped` pour la semaine d'un modèle.

La même réponse contient un texte, que Scout n'utilise pas. Réseau coupé, ce texte redonne d'anciens chiffres sans le signaler, et Scout dépasserait sa limite en croyant avoir de la marge. Le rapport, lui, répond `null` dès que la dernière lecture a plus d'une minute.

Le rapport existe depuis Claude Code 2.1.273 (15 septembre 2026), dans un format annoncé comme expérimental. S'il manque ou s'il change, Scout n'appelle plus Claude et dit quoi mettre à jour.

Lire le jeton de connexion dans le trousseau du système est exclu : les [règles d'Anthropic](https://code.claude.com/docs/en/legal-and-compliance) interdisent aux développeurs de collecter, stocker ou relayer les identifiants Claude.ai.

La réponse décrit aussi l'activité de l'utilisateur, noms de dossiers compris. Scout garde les pourcentages et les heures de remise à zéro. Il n'enregistre ni n'affiche le reste.

### Règles

| Situation | Comportement |
|---|---|
| Sous les deux pourcentages | La boucle tourne. La jauge est relue avant chaque lot envoyé à Claude |
| L'un des deux atteint | **Tout s'arrête**, relevé compris, jusqu'à la remise à zéro. Le tableau de bord dit laquelle des deux limites est atteinte, à quel pourcentage, et l'heure de reprise |
| L'utilisateur change un pourcentage | La boucle relit la jauge en une dizaine de secondes, puis reprend ou s'arrête. La semaine d'un modèle suit le pourcentage de la semaine |
| Jauge illisible | Aucun appel à Claude tant qu'elle le reste, avec un avertissement visible. Le relevé continue |
| Jauge illisible pendant un arrêt | L'arrêt tient au moins jusqu'à l'heure de reprise annoncée : ne plus savoir n'est pas être sous la limite |
| Claude absent ou déconnecté | Pas d'appel. Le relevé continue, les annonces attendent d'être lues |

La jauge porte sur tout le compte, usage personnel compris. Si l'utilisateur travaille beaucoup avec Claude, Scout lui laisse la place.

Le relevé des annonces ne consomme rien sur l'abonnement. Seules les questions posées à Claude en utilisent : lire une annonce, en comparer deux, juger un bien, comprendre une recherche écrite en une phrase, lire une alerte ou une page envoyée que les règles n'ont pas comprise. L'arrêt complet, relevé compris, est une décision du projet (D3).

### Appeler Claude

- **Sans outil et sans contexte personnel.** Mode sûr, aucun outil, aucun serveur MCP, aucun réglage ni `CLAUDE.md` de l'utilisateur, dossier vide, aucune trace de session. Ni titre de session (`CLAUDE_CODE_DISABLE_TERMINAL_TITLE`) : pour en trouver un, Claude Code relirait chaque question en entier.
- **Avec un texte neutralisé.** Même sans outil, Claude Code prend un « / » en tête de question pour une commande et joint le fichier désigné par « @chemin ». Scout place donc une ligne fixe devant chaque texte et y remplace « @ » par « (at) ». Il coupe aussi les pièces jointes de Claude Code (`CLAUDE_CODE_DISABLE_ATTACHMENTS`) : chaque protection tient si l'autre lâche.
- **Avec des annonces bien séparées.** Chacune est placée entre deux lignes que son texte ne peut pas deviner. Claude se laissait pourtant prendre par une imitation, et ne lisait plus ce qui la suivait, « viager » compris : Scout remplace donc les suites de « = » d'une annonce, et celles des signes qui leur ressemblent. Il retire aussi les signes invisibles, qui coupent un mot ou cachent un message. Ce que Scout ajoute au-dessus d'une annonce a aussi sa ligne : sans elle, une annonce qui imitait cette note faisait parfois taire sa voisine.
- **Avec une réponse surveillée.** Claude Code ajoute de lui-même au contexte l'adresse e-mail du compte et le chemin du dossier de travail. Une annonce piégée peut donc demander à Claude de les recopier. Une citation absente du texte de l'annonce est donc refusée, avec l'information qu'elle devait prouver. Une citation qui dit autre chose l'est aussi : « 3 chambres » ne prouve pas quatre chambres, et « jardin » ne prouve pas qu'il n'y en a pas. Seule exception, le type de vente : quand la citation ne suffit pas à le dire, il devient « à vérifier » au lieu d'être oublié. La seule phrase que Claude écrit lui-même est refusée si elle contient un lien, une adresse, un numéro, même en toutes lettres, ou un chiffre que l'annonce ne donne pas. Elle l'est aussi si elle s'adresse au lecteur, ou lui demande de l'argent, un papier ou un mot de passe. Et si elle prête au bien un défaut dont rien ne parle : Claude a déjà dit « mitoyenne » d'une maison individuelle, parce que les autres maisons de la question l'étaient. Scout repose alors la question pour ce bien seul, une fois. Et le silence de Claude ne rassure jamais seul : si le texte dit « viager » ou « vendu loué », la vente reste « à vérifier ». Scout ne tire jamais d'une réponse une adresse, un lien ou un destinataire.
- **Essayé avec des annonces piégées.** `python -m tests.eval.injection` en montre une quarantaine, toutes inventées, au vrai Claude : aucune ne passe pour vraie. À refaire à chaque nouvelle version de Claude Code, d'un modèle ou d'une consigne.
- **Par lots.** Huit annonces par appel au plus, moins quand leurs textes sont longs : la consigne et la forme de la réponse font lire environ 4 500 tokens à Claude avant même la première annonce.
- **À un coût mesuré.** Les 24 et 25 décembre 2026, avec Haiku et de vraies annonces : environ 2 800 tokens pour lire une annonce (1 700 lus, 1 100 écrits), puis 1 800 pour résumer un bien (1 300 lus, 500 écrits), par lots de six. Comparer deux annonces en prend 2 300 (1 500 lus, 800 écrits). `python -m tests.eval.reading` et `python -m tests.eval.comparing` refont ces mesures.
- **Avec un format imposé.** L'option `--json-schema` contraint la réponse, et Scout la vérifie à la réception : sa forme dans `scout/brain/schemas.py`, ses citations dans `scout/brain/proofs.py`, à l'aide des mots de `vocabulary.py` et des nombres de `figures.py`. Ce qui n'y répond pas est laissé de côté, sans perdre le reste.
- **Avec le modèle adapté.** Haiku lit les annonces, les compare et donne un avis sur les souhaits. Mesuré sur les mêmes annonces inventées, il se trompe aussi peu que Sonnet et pèse environ six fois moins sur l'abonnement. Pour comparer, il hésite plus : 26 biens identiques reconnus sur 63 questions, contre 55 pour Sonnet, et aucune erreur pour l'un ni pour l'autre. Sonnet comprend la phrase écrite dans « Ma recherche » : il répond plus vite, et quelqu'un attend. Un nom court suit les mises à jour de Claude.
- **Connexion vérifiée** par `claude auth status`, qui indique si l'utilisateur est connecté sans exposer de jeton.

La documentation annonce que `--bare`, qui ignore la connexion Claude.ai, deviendra le comportement par défaut de `claude -p`. Ce jour-là, la jauge manquera : Scout n'appellera plus Claude et demandera une mise à jour (essayé le 23 décembre 2026 avec cette option).

## Données

| Table | Contenu |
|---|---|
| `searches` | Recherches : nom, critères, niveaux, trajets, active ou non |
| `sources` | Réglage et état de chaque site et de chaque service public : dernier passage, ce qui y était cherché, dernière erreur, pause après un refus, ce que le site permet de faire de ses textes |
| `agencies` | Une agence suivie, en plus de sa ligne dans `sources` : distance, dernier examen, lecteur trouvé, mentions légales et clause |
| `town_pages` | Recherches par commune, pour les sites dont les adresses ne disent pas la ville |
| `switches` | Ce que l'utilisateur éteint d'un bloc, comme les agences locales |
| `listings` | Une ligne par annonce et par site : adresse, titre, description, adresses des photos, première et dernière vue, retrait |
| `captures` | Pages envoyées par l'extension et textes collés, en attente de lecture. Leur contenu est effacé une fois lu ; reste ce qu'ils sont devenus |
| `browsers` | Navigateurs reliés à Scout : nom, date, nom tiré au hasard par l'extension et empreinte de son jeton |
| `mailbox` | La boîte des alertes : adresse, serveur, état, dernier message regardé. Son mot de passe est dans le trousseau |
| `alerts`, `alert_cards` | Alertes reçues : portail, date, nombre d'annonces. Et, le temps que Claude les lise, les quelques lignes qu'aucune règle n'a comprises |
| `public_answers` | Dernière réponse des services publics, par commune, par lieu ou par trajet, avec sa date. Ou pourquoi il n'y en a pas |
| `properties` | Un bien. Chaque annonce en reçoit un dès son enregistrement ; le regroupement en réunit plusieurs. L'adresse d'une ancienne fiche mène toujours au bon bien |
| `pairs` | Deux annonces qui se ressemblent : même bien ou non, pourquoi, et qui l'a dit (règles, Claude ou utilisateur) |
| `listing_towns` | Communes où une annonce peut être : seules celles d'une même commune sont comparées |
| `prices` | Historique des prix |
| `drops` | Baisses de prix : quel bien, de combien, pourquoi, quand, si elle tient encore, et si l'utilisateur l'a vue. Une baisse annulée reste notée : revenue, elle n'est pas nouvelle |
| `facts` | Un fait par critère, sa citation et son origine : champ de l'annonce, texte lu par Claude, expression reconnue dans le texte, liste du site, données publiques |
| `opinions` | Avis de Claude sur chaque souhait libre, avec les mots de l'annonce |
| `matches` | Résultat d'un bien pour une recherche : verdict, note, raisons, phrase de Claude |
| `decisions` | Choix de l'utilisateur : étape d'un bien gardé, écarté et pourquoi, cœur, notes |
| `controls` | Demandes du tableau de bord à la boucle : pause, reprise (Scout repart aussitôt voir les sites), passage immédiat, recherche modifiée, pourcentages d'arrêt changés, essai de la boîte mail. Seul un pourcentage plus haut peut lever un arrêt dû à l'abonnement |
| `limits` | Pourcentages d'arrêt choisis dans « État », pour 5 heures et pour la semaine. Ils passent avant ceux de `scout.yaml` |
| `loop_state` | Dernier signe de vie de la boucle, pause en cours et son motif, heure de reprise, dernière jauge lue, réglages suivis |
| `runs` | Journal des passages : trouvées, nouvelles, ouvertes, erreurs |
| `requests` | Une ligne par requête : heure, site, adresse, réponse. Sert au rythme, au plafond quotidien et à la preuve |
| `brain_calls` | Appels à Claude : tâche, modèle, tokens |

`sources` et `requests` sont créées au jalon 2, `opinions` au jalon 4, `captures`, `browsers`, `mailbox`, `alerts` et `alert_cards` au jalon 5, `agencies`, `town_pages`, `switches`, `pairs` et `listing_towns` au jalon 6, `public_answers` au jalon 7, `drops` avec les baisses de prix, les autres au jalon 1.

Verdicts possibles : **retenue**, **à vérifier** (une information obligatoire manque), **écartée** avec son motif. Les annonces écartées restent consultables, pour repérer un critère trop strict. Un bien qu'aucune recherche ne vise n'a pas de verdict.

Quand les critères changent, Scout recalcule les verdicts à partir des faits enregistrés. Il n'ouvre une page que si l'annonce avait été écartée sur sa seule adresse. Il ne rappelle Claude que pour ce qui est nouveau : un souhait libre ajouté, une annonce écartée avant d'avoir été lue, ou la phrase d'un bien auquel manque un critère souhaité qui vient de changer. Si la recherche regarde ailleurs ou plus loin, un passage part aussitôt.

## Tableau de bord

| Page | Contenu | Jalon |
|---|---|---|
| Nouveautés | Annonces à trier, avec les raisons. Le jour le plus récent d'abord et, dans chaque jour, les mieux notées. Trois onglets : nouvelles, déjà en ligne au premier passage, écartées par Scout | 3 et 4 |
| Suivi | Biens gardés, étape par étape : à contacter, à visiter, visite prévue, visité, offre faite, sans suite. Coups de cœur, notes et baisses de prix | 3 et 8 |
| Baisses de prix | Les biens qui coûtent moins qu'avant, le nombre de nouveaux dans le menu, et ceux dont Scout demande si c'est le même | 7 |
| Ma recherche | Critères et niveaux, saisie par formulaire, puis par phrase | 3 et 4 |
| Sources | Réseaux, agences locales et services publics : activer, voir les pannes et les clauses, brancher les alertes e-mail | 3, 5, 6 et 7 |
| État | Jauge Claude, ce que Scout en a pris, pourcentages où il s'arrête, pause, dernier passage, journal | 3 et 4 |
| Ajouter une annonce | Coller une annonce, installer et relier l'extension, voir ce que sont devenus les derniers envois | 5 |
| Carte | Les biens à trier et ceux que l'utilisateur suit, les adresses qui comptent pour lui, et d'où l'on y arrive à temps | 7 |

Pages en HTML, CSS et JavaScript sans étape de compilation : on modifie un fichier, on recharge. Une page est un cadre vide que son script remplit en interrogeant l'API. Les parts communes (couleurs, boutons, ligne d'un bien, textes) sont dans `base.css`, `base.js` et `estate.js`. Règles et vérifications : [design](design.md).

`scout demo` montre tout cela sans rien relever. La boucle, la base, les critères et les pages sont les vrais ; seuls les sites, leur accès, les données publiques, la jauge et les réponses de Claude sont inventés, et les photos dessinées. Les annonces suivent la recherche : n'importe quelle commune en reçoit, d'un réseau comme des agences du coin, et un bien sur quatre est vendu par deux d'entre eux. `scout demo --blank` commence sans recherche, comme au premier jour.

## Lancement

`scout start` lance les deux moitiés sans garder de fenêtre ouverte (`scout/start.py`) :

1. Un surveillant part en arrière-plan. Un verrou, `start.lock`, empêche d'en avoir deux.
2. Il lance `scout run` et `scout dashboard`, chacun dans son programme. Celui qui tombe est relancé : après deux secondes, puis dix, puis une minute, jusqu'à un quart d'heure s'il tombe toujours. Ses derniers mots, gardés dans `logs/`, sont montrés par `scout start` et `scout status`. Celui que l'utilisateur fait déjà tourner dans une fenêtre lui est laissé.
3. La page s'ouvre dès que le tableau de bord répond. Taper `scout start` une seconde fois ouvre seulement la page.

Un fichier, `start.on`, dit que Scout doit tourner, et le surveillant le regarde deux fois par seconde. `scout stop` l'efface : cela marche même quand le disque est plein, et même si le surveillant n'a pas fini de démarrer. Retaper `scout start` le touche : une moitié qui attendait est alors relancée aussitôt. Les deux moitiés lisent un tuyau que lui seul tient : quand il s'arrête, ou s'il est tué, ce tuyau se ferme et elles s'arrêtent proprement.

Démarrer avec l'ordinateur tient en un petit fichier (macOS, Linux) ou en une ligne du registre (Windows), pour cet utilisateur seulement (`scout/core/autostart.py`). Aucun droit d'administrateur n'est demandé. Il contient le chemin de ce Scout et de ses données : si l'un des deux change de place, la page « État » montre l'interrupteur éteint.

Un programme lancé ainsi ne connaît pas les dossiers que le terminal connaît, et certains outils, comme nvm, y rangent la commande `claude`. Chaque fois que Scout la trouve, il note donc où elle est (`claude.txt`, dans ses données), et il regarde là quand le chemin habituel ne la donne pas (`locate`, `scout/brain/runtime.py`).

## Les notifications

Éteintes par défaut. Allumées dans « État », elles disent sur l'écran combien de biens sont arrivés et combien de prix ont baissé. Un essai s'affiche aussitôt.

- **Quoi.** Les biens de l'onglet « Nouvelles » encore à trier, et les baisses que l'utilisateur n'a pas vues. Chaque bien et chaque baisse sont annoncés une seule fois (`scout/store/notices.py`), et un bien nouveau dont le prix a baissé compte pour une baisse. Ne sont pas annoncés : ce qui est arrivé avant qu'on les allume, un bien envoyé ou déjà trié par l'utilisateur, et un bien connu qui revient sous un autre numéro.
- **Quand.** Une par demi-heure au plus, entre 8 h et 22 h (`scout/search/steps/telling.py`). Un bien attend une heure au plus que sa page soit ouverte, puis lue par Claude : l'un ou l'autre l'écartera peut-être. Pendant une pause, rien n'est annoncé : tout l'est à la reprise.
- **Comment.** Avec ce que chaque système a déjà (`scout/notify.py`) : `osascript` sur macOS, PowerShell sur Windows, `notify-send` sur Linux. Rien ne quitte l'ordinateur. Le texte ne nomme ni ville, ni prix, ni bien : il peut s'afficher sur un écran verrouillé.
- **Limites.** macOS et Windows ne disent pas quand ils gardent une notification pour eux : la page explique où l'autoriser. Un refus que Scout entend est montré dans « État », et sa raison notée dans le journal. Sur macOS, un clic dessus ouvre « Éditeur de script », pas Scout. Windows et Linux n'ont pas été essayés en vrai.

## Les nouvelles versions

Une fois par jour, tant qu'une recherche est active, Scout demande à GitHub quelle version est publiée (`scout/search/steps/updating.py`). Si elle est plus récente, la page « État » et `scout status` le disent, avec la phrase à écrire à Claude Code. Rien n'est téléchargé ni installé tout seul. GitHub voit l'adresse Internet de l'ordinateur et le numéro de version de Scout, comme tous les sites que Scout visite. Un essai qui échoue n'est pas une panne : il est noté dans le journal, et recommencé une heure plus tard. L'interrupteur est dans « État ».

## Réglages techniques

`scout.yaml` est facultatif. Il se place dans le [dossier de Scout](installation.md#ce-qui-est-installé-et-où), à côté de `data`, et n'est lu qu'au lancement : après un changement, il faut relancer Scout. Valeurs par défaut :

```yaml
claude:
  five_hour_max_percent: 80          # de 10 à 95 ; ce que l'on choisit dans « État » passe avant
  weekly_max_percent: 80             # de même
  reading_model: haiku               # lit les annonces
  scoring_model: haiku               # donne un avis sur les souhaits
  sentence_model: sonnet             # comprend la phrase écrite dans « Ma recherche »
search:
  interval_minutes: 120
  mailbox_minutes: 10                # boîte des alertes
  seconds_between_requests: 3        # par site
  max_pages_per_source_per_day: 300
dashboard:
  port: 5757
```

## Sécurité et vie privée

- **Tableau de bord fermé.** Il n'écoute que sur `127.0.0.1` et exige une clé, gardée dans un fichier que seul l'utilisateur peut lire. `scout start` ouvre le navigateur avec un ticket valable une fois, cinq minutes, que la page échange contre la clé. Cette clé reste la même d'un lancement à l'autre, pour qu'un favori marche toujours. Risque accepté sur un ordinateur partagé : pendant que Scout est arrêté, une autre personne qui y a sa session peut prendre son port et recevoir la clé d'un onglet resté ouvert. Pas de cookie : un navigateur l'enverrait à tout programme de l'ordinateur. Une requête venue d'un autre site est refusée. Seule une extension reliée peut déposer une page, et rien d'autre : ni lire une annonce, ni changer un réglage. Un envoi trop gros est refusé, et un envoi trop lent est coupé au bout de trente secondes.
- **Pages sans code étranger.** Rien n'est chargé d'ailleurs, sauf des images : les photos et le fond de carte. La carte est dessinée par Leaflet, le seul code de Scout que d'autres ont écrit : il est livré avec lui, tel que ses auteurs l'ont publié, et un test le vérifie. Seules les deux pages qui ont une carte s'en servent. Une annonce ne peut pas glisser de code : ses textes sont affichés comme des textes, et le navigateur refuse tout le reste.
- **Textes non fiables.** Une annonce ou un e-mail peut contenir des consignes destinées à l'IA. Claude n'a aucun outil, et sa réponse ne déclenche aucune action.
- **Réseau surveillé.** Une seule porte vers les sites, `scout/search/fetch.py`, qui applique toutes les [règles de collecte](sources.md#règles-que-le-code-impose-à-toutes-les-sources). Elle ne sort jamais du site demandé et ne mène jamais au réseau local de l'utilisateur.
- **Pages piégées.** Le site d'une agence inconnue peut envoyer une page faite pour bloquer Scout. Sa taille, sa profondeur et le nombre de ses liens sont bornés, bien au-dessus de ce que montrent les vraies pages.
- **Boîte mail dédiée.** Scout ne lit qu'une adresse réservée aux alertes, sans rien modifier ni supprimer. S'il y trouve surtout d'autres messages, il ne les ouvre pas et prévient. S'il n'y reconnaît aucune alerte, il dit de quels sites viennent ceux qu'il a trouvés. Le mot de passe va dans le trousseau du système, jamais en base ni dans les journaux ([détails](sources.md#alertes-e-mail-et-accès-à-la-messagerie)). Si l'ordinateur n'a pas de trousseau sûr, Scout refuse de le garder et le dit.
- **Fausses alertes.** N'importe qui peut écrire à cette adresse. Un message qui imite un portail peut montrer une annonce inventée. S'il porte le numéro d'une annonce que Scout a déjà, il peut aussi changer son prix, la dire vendue, ou lui donner une photo si elle n'en a pas et que Scout n'a jamais vu sa page. Il ne peut rien de plus : ses liens ne sont gardés que s'ils mènent à ce portail, aucun n'est suivi, et son texte est traité comme celui d'une annonce. Sa photo, elle, s'affiche depuis l'adresse qu'il donne : celui qui l'a envoyé peut savoir qu'elle a été regardée.
- **Coordonnées retirées.** Téléphones et e-mails sont effacés avant tout enregistrement, dans les descriptions, dans ce que l'extension envoie, dans ce qui suit « ? » dans l'adresse d'une page, et jusque dans les journaux de Scout, même écrits en code HTML. Un nom cité dans une description peut y rester, comme un numéro écrit d'une façon inhabituelle. Dans une page qui attend d'être lue, un numéro coupé en morceaux par la mise en page reste aussi, jusqu'à ce qu'elle soit effacée. Ce qui est effacé l'est vraiment : la base écrase la place au lieu de la dire libre (`secure_delete`).
- **Ce qui sort de la machine.** Une adresse tapée dans « Ma recherche » va à l'IGN, sur un clic. Les sites consultés voient quelles annonces Scout ouvre, donc la zone recherchée. Les textes des annonces, vos souhaits, vos critères et la phrase que vous écrivez vont à Claude, avec votre abonnement. De vos critères de lieu et de budget, il apprend seulement si un bien les remplit : ni l'endroit, ni un montant. Mais une alerte rappelle parfois la recherche qui l'a fait partir, lieu et budget compris : il la voit quand il lit cette alerte. Pour comparer deux annonces, il en lit les deux textes. Il lit aussi les lignes d'une alerte que les règles ne comprennent pas, et les pages envoyées dans le même cas, si elles ont tout d'une annonce de vente.
- **Ce que voient les services publics.** Pour calculer les temps, l'IGN reçoit l'adresse de chaque trajet, sans son nom ni le vôtre, et rien sur les biens. data.gouv.fr reçoit les communes des biens que Scout retient, Géorisques leur position à cent mètres près, ou leur commune. Le fond de carte vient de l'IGN, qui voit donc quel endroit la carte montre : autour du bien, sur sa fiche. Le journal des requêtes garde ces adresses trente jours, sur cet ordinateur seulement.
- **Photos à distance.** Affichées depuis le site d'origine, sans lui indiquer d'où vient la visite. Scout n'accepte qu'une adresse en `https://` qui porte un nom public : ni `localhost`, ni un appareil du réseau de l'utilisateur. Limite : un nom public peut mener à une adresse locale, et rien ne le dit à la page.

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
│   ├── demo/             démonstration : sites, annonces, photos et lectures inventés
│   ├── core/             vocabulaire commun
│   ├── store/            base SQLite
│   ├── brain/            Claude et garde-fou
│   ├── search/           moitié « recherche »
│   │   ├── steps/        étapes d'un passage
│   │   ├── sources/      un fichier par site
│   │   ├── mail/         alertes e-mail : la boîte, le découpage, la lecture
│   │   ├── local/        agences locales : annuaire, conditions, lecteurs
│   │   └── enrich/       données publiques : un fichier par service
│   ├── dashboard/        moitié « présentation »
│   │   ├── api/          routes locales
│   │   └── static/       HTML, CSS, JavaScript
│   ├── extension/        extension du navigateur, donnée par le tableau de bord
│   └── prompts/          consignes envoyées à Claude
├── tests/
│   ├── eval/             mesurer comment Claude lit, sur de vraies annonces gardées chez soi
│   └── fixtures/         annonces inventées
├── tools/                outils du projet : mise à jour des communes et de l'annuaire des agences, paquets de l'extension
├── docs/                 installation, cadrage, critères, sources, repères, architecture, design, jalons
│   └── guides/           pas à pas pour l'utilisateur : ses alertes e-mail, l'extension
└── data/                 base, copies des plans de site et journaux (ignoré par git)
```
