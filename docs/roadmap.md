# Jalons

Chaque jalon livre quelque chose d'utilisable et se termine par une validation.

| Jalon | Résultat | État |
|---|---|---|
| 0. Cadrage | Décisions, critères et sources validés | Terminé le 23 décembre 2026 |
| 1. Socle | Une boucle qui tourne à vide et s'arrête à 80 % | Écrit, en essai |
| 2. Collecte | Cinq réseaux d'agences en base, sans IA | Écrit, en essai |
| 3. Tableau de bord | Régler sa recherche et trier | Écrit, en essai |
| 4. Lecture par Claude | Descriptions lues, notes expliquées | Écrit, en essai |
| 5. Grands portails | Leboncoin, SeLoger et autres, par alertes e-mail et par extension | Écrit, en essai |
| 6. Couverture maximale | Dix-sept réseaux, les agences locales, doublons regroupés | Écrit, en essai |
| 7. Données publiques | Prix du marché, risques, temps de trajet, carte | Écrit, en essai |
| Baisses de prix | Les biens qui coûtent moins qu'avant, même remis en vente | Écrit, en essai |
| 8. Version 1.0 | Installation sans terminal | En cours |

## Ordre et travail en parallèle

```
0 ── 1 ──┬── 2 Collecte ─────────┬── 4 ──┬── 5 Grands portails ────┬── 8
         └── 3 Tableau de bord ──┘       ├── 6 Couverture ─────────┤
                                         └── 7 Données publiques ──┘
```

Les jalons 2 et 3 avancent en même temps : ils ne se rejoignent que par la base et le vocabulaire commun. Les jalons 5, 6 et 7 aussi. Chacun garde sa propre validation.

À l'intérieur d'un jalon, le travail se divise en lots qui ne touchent pas aux mêmes fichiers. Une source d'annonces, un lecteur de sites d'agences ou une page du tableau de bord forme un lot : c'est aussi la bonne taille pour une première contribution.

## Jalon 0. Cadrage

**Contenu**

- Valider les [décisions](cadrage.md#décisions).
- Valider la [liste des critères](criteres.md).
- Lire les conditions d'utilisation des sources. Fait le 23 décembre 2026 pour la première vague et l'essentiel de la deuxième ([résultat](sources.md#état-des-sources)).

**Fini quand** les décisions et la liste des critères sont validées, et que chaque source de la première vague a un avis daté sur ses conditions d'utilisation. C'est le cas depuis le 23 décembre 2026. La recherche réelle pour les essais est arrivée le même jour. Elle reste hors du dépôt.

## Jalon 1. Socle

**Contenu**

- Commandes `scout run`, `scout status` et `scout login`, qui ouvre la connexion officielle à Claude.
- Base et migrations, réglages, dossier utilisateur, verrou contre un double lancement.
- Boucle : passages, pauses, arrêt propre, reprise après veille.
- Module `brain` : appel isolé, jauge, arrêt à 80 %.
- Tests automatiques sur macOS, Linux et Windows. Modèles de tickets et de demandes d'ajout.
- Installation guidée, première version : une phrase écrite dans Claude Code installe Scout et vérifie qu'il marche. Chaque jalon suivant la complète.

**Fini quand**

- la boucle tourne 24 heures à vide sans erreur ;
- `scout status` affiche la vraie jauge et son heure de remise à zéro ;
- une jauge simulée à 80 % provoque l'arrêt, puis la reprise après la remise à zéro ;
- sur un ordinateur où Scout est absent, la phrase d'installation mène à un `scout status` qui fonctionne ;
- un test échoue si la recherche et la présentation s'importent l'une l'autre ;
- aucun test n'appelle le réseau ni Claude.

## Jalon 2. Collecte

Safti ouvre la voie : ville et date dans le plan de site, données complètes sur la fiche. IAD, Orpi, Foncia et Citya suivent en parallèle.

**Contenu**

- Règles communes de collecte : nom du robot, `robots.txt`, rythme, plafond, arrêt au premier refus.
- Contrat d'une source, étapes 1, 2, 3, 4 et 9 de la [boucle](architecture.md#la-boucle-de-recherche).
- Règle de chaque critère, communes et rayon.
- Les cinq réseaux de la première vague.

**Fini quand**

- les cinq réseaux donnent de vraies annonces correspondant à la recherche d'essai, avec prix, surface, pièces, ville et lien (zone élargie pour un réseau qui n'y a rien) ;
- un second passage lancé aussitôt n'ouvre aucune fiche déjà lue ;
- une annonce retenue est relue une fois par jour au plus, et une baisse de prix simulée est enregistrée ;
- un refus simulé met la source en pause et apparaît dans `scout status` ;
- le journal montre au moins trois secondes entre deux requêtes à un même site.

## Jalon 3. Tableau de bord

**Contenu**

- Pages Nouveautés, Suivi, Ma recherche, Sources et État.
- Formulaire de critères avec les trois niveaux. Export et import d'une recherche.
- Garder, écarter avec un motif, prendre des notes. Les annonces écartées par Scout restent consultables.
- Commandes `scout dashboard` et `scout demo`, la seconde avec des annonces inventées.
- Utilisable au clavier et lisible dans une fenêtre étroite. Il ne s'ouvre que sur l'ordinateur où Scout est installé.

**Fini quand** une personne qui découvre Scout règle sa recherche et trie dix annonces sans aide, et que tout se fait au clavier et dans une fenêtre étroite.

## Jalon 4. Lecture par Claude

**Contenu**

- Lecture des descriptions, avec citation pour chaque fait.
- Note et explication en une phrase, souhaits libres compris.
- Saisie de la recherche par une phrase.
- Consommation affichée.

**Fini quand**

- sur 50 annonces annotées à la main, au moins 95 % des faits extraits sont justes, et tous ont une citation ;
- un viager est écarté quand la recherche l'exclut ;
- une pause au milieu d'un lot ne fait ni perdre ni relire deux fois une annonce ;
- une annonce piégée, qui contient des consignes pour l'IA, est lue comme une annonce ordinaire ;
- la consommation moyenne par annonce est mesurée et publiée dans la documentation.

## Jalon 5. Grands portails

**Contenu**

- Lecture d'une [adresse e-mail dédiée](sources.md#alertes-e-mail-et-accès-à-la-messagerie), en lecture seule.
- Lecture des alertes de Leboncoin, SeLoger, PAP et Bien'ici.
- Extension : un clic envoie l'annonce affichée. Pour Chrome, Edge et les navigateurs qui en dérivent ; pour Firefox, une fois signée ([jalon 8](#jalon-8-version-10)).
- Ajout d'une annonce par copier-coller, avec n'importe quel navigateur.
- Guides illustrés : créer ses alertes, installer l'extension.

**Fini quand**

- une alerte reçue de chacun des quatre portails devient une annonce au relevé suivant, sans qu'aucun e-mail soit modifié ;
- le journal ne montre aucune requête de Scout vers ces portails ;
- un clic sur une annonce affichée la fait apparaître dans Scout en moins d'une minute, sauf pendant une pause à 80 % ou sur un site dont les conditions l'interdisent ;
- un test vérifie que l'extension ne demande aucun accès permanent aux sites et que son code n'ouvre ni onglet ni page.

## Jalon 6. Couverture maximale

**Contenu**

- La [deuxième vague](sources.md#deuxième-vague-jalon-6) de réseaux, soit douze de plus.
- Les [agences locales](architecture.md#les-agences-locales) : annuaire livré avec Scout, contrôle de leurs conditions, lecture générique.
- [Regroupement](architecture.md#le-même-bien-sur-plusieurs-sites) du même bien publié sur plusieurs sites, annulable d'un clic.
- Demandes d'accord aux réseaux qui interdisent les robots.

**Fini quand**

- douze réseaux au moins sont actifs, ceux du jalon 2 compris ;
- dans le département d'essai, chaque agence indépendante qui a un site est classée : lue, illisible, ou fermée par un refus ou par ses conditions ;
- trois sur quatre au moins de celles qui affichent leurs prix et l'autorisent sont lues ;
- sur 100 regroupements vérifiés à la main, deux au plus sont faux.

## Jalon 7. Données publiques

**Contenu**

- Prix au m² comparé aux ventes récentes de la commune.
- Risques connus à proximité.
- Temps de trajet vers plusieurs adresses à la fois, par exemple le travail et la famille.
- Carte.

**Fini quand** chaque fiche affiche ces informations avec leur source et leur date, ou indique pourquoi elles manquent.

## Baisses de prix

Ajouté le 27 décembre 2026, entre les jalons 7 et 8.

**Contenu**

- Une page « Baisses de prix », et le nombre de nouvelles baisses dans le menu.
- Le prix suivi par bien : baissé, remis en vente sous une autre annonce, ou moins cher dans une autre agence.
- Une question quand Scout n'est pas sûr que deux annonces parlent du même bien.
- « Pour négocier », sur la fiche : les prix et leurs dates, la durée de la vente, l'écart avec le marché.

**Fini quand**

- une baisse simulée de chacune des trois sortes arrive sur la page au passage suivant ;
- un bien écarté pour une autre raison que son prix n'y revient jamais ;
- une question à laquelle on a répondu n'est plus posée.

Une notification sur l'ordinateur s'y ajoute avec le jalon 8, si on l'allume dans « État ».

## Jalon 8. Version 1.0

**Contenu**

- Dans « Suivi » : un cœur, et deux étapes de plus, « À visiter » et « Offre faite ».
- Une seule commande, `scout start`, lance Scout et son tableau de bord, sans fenêtre à garder ouverte. Démarrage avec l'ordinateur. On installe une version publiée, jamais le travail en cours. Une version plus récente est signalée, jamais installée toute seule.
- Premier lancement guidé : quatre étapes, cochées toutes seules, de Claude aux notifications.
- Pourcentages de l'abonnement où Scout s'arrête, réglables dans « État » : un pour 5 heures, un pour la semaine.
- Extension publiée dans les boutiques de Chrome et de Firefox.
- Notification sur l'ordinateur, baisses de prix comprises, éteinte tant qu'on ne la demande pas. Guide utilisateur.
- Audit de sécurité et avis d'un juriste sur la collecte.

**Fini quand** une personne sans connaissance technique installe Scout, le connecte à Claude et voit ses premières annonces, seule.

Scout s'installe par une phrase dans Claude Code. Un installeur à double-cliquer demanderait un compte Apple et un certificat Windows payants : il n'est pas prévu.

À prévoir : des [frais d'inscription](https://developer.chrome.com/docs/webstore/register) à la boutique de Chrome.

## Après la 1.0

Location, consultation depuis un téléphone, avis par personne dans un foyer, zone dessinée sur la carte, accès aux annonces depuis Claude.
