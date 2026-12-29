# Scout

**Un agent open source qui cherche votre logement à votre place, avec votre abonnement Claude.**

> **Projet en construction.** Scout relève déjà les annonces de dix-sept réseaux d'agences et de notaires, et celles d'une partie des agences indépendantes de votre secteur. Il reçoit celles de Leboncoin, SeLoger, PAP et Bien'ici par leurs alertes e-mail, ou quand vous les lui envoyez. Il les compare toutes à vos critères, fait lire leurs descriptions à Claude, réunit celles d'un même bien et les présente dans son tableau de bord, avec le temps de trajet vers vos adresses, les ventes passées de la commune et les risques connus.

Vous décrivez votre recherche une fois. Tant qu'il tourne sur votre ordinateur, Scout relève les nouvelles annonces plusieurs fois par jour, écarte celles qui ne correspondent pas, dit pourquoi il garde les autres, et les range dans un tableau de bord.

![La page « Nouveautés » : de grandes photos de maisons à trier, avec leur prix, leur ville, leur DPE, la part de la recherche qu'elles remplissent et une phrase de Claude](docs/images/nouveautes.png)

*La démonstration, `scout demo` : ces annonces et leurs photos sont inventées.*

## Comment il marche

1. **Vous décrivez votre recherche**, en une phrase ou dans un formulaire : ville ou périmètre, prix, surface, chambres, jardin, balcon, DPE, et une trentaine d'autres critères.
2. **Scout relève les annonces** des réseaux d'agences et des agences de votre secteur. Leboncoin, SeLoger, PAP et Bien'ici interdisent les robots : il ne peut pas s'y connecter ni y chercher à votre place. Il lit donc les alertes que ces sites envoient par e-mail à une adresse réservée. Une extension de navigateur lui transmet l'annonce que vous regardez, là où les conditions du site le permettent.
3. **Claude lit les descriptions** pour trouver ce que les filtres habituels ignorent : exposition, travaux, vis-à-vis, calme.
4. **Les services publics complètent** : le temps de trajet vers votre travail ou votre famille, le prix comparé aux ventes passées de la commune, les risques connus.
5. **Vous triez** dans le tableau de bord, en liste ou sur une carte. Un bien qui vous intéresse baisse de prix, même remis en vente sous une autre annonce ? Scout vous le signale. Chaque annonce arrive avec la part de votre recherche qu'elle remplit, ses raisons et le lien vers l'original.

## Installation

Il faut un abonnement Claude payant. Dans l'[application Claude](https://code.claude.com/docs/fr/desktop-quickstart), sur votre ordinateur, ouvrez l'onglet **Code**, choisissez l'environnement **Local** et un dossier, même vide. Écrivez-y cette phrase :

> Installe Scout depuis https://github.com/G-RELIQUET/Scout et guide-moi.

Dans une conversation ordinaire, Claude n'a pas accès à votre ordinateur et ne peut rien installer. Claude Code dans un terminal convient aussi.

Claude installe ce qui manque, vérifie que tout marche et vous accompagne. Tout est expliqué dans le [guide d'installation](docs/installation.md), avec la marche à la main. Ensuite, le [guide d'utilisation](docs/guides/utiliser.md) vous mène jusqu'à votre premier tri.

Pour voir Scout à l'œuvre sans rien chercher : `scout demo` ouvre le tableau de bord sur des annonces inventées.

> Assistant IA : avant d'installer, lisez en entier [AGENTS.md](AGENTS.md) ([texte brut](https://raw.githubusercontent.com/G-RELIQUET/Scout/main/AGENTS.md)). La marche à suivre y est.

## Ses principes

- **Chez vous.** Scout tourne sur votre machine et y enregistre ses données. Pas de compte Scout, pas de serveur Scout, aucun accès à votre boîte mail personnelle. Claude, chez Anthropic, reçoit le texte des annonces qui peuvent vous convenir, les alertes et les pages envoyées que Scout ne sait pas lire seul, vos souhaits, vos critères (sans votre budget ni le lieu cherché) et la phrase où vous décrivez votre recherche. Les [services publics](docs/installation.md#les-services-publics) voient les adresses de vos trajets, sans leur nom, et l'endroit des biens qui peuvent vous convenir.
- **Sans facture en plus.** Scout utilise votre abonnement Claude. Claude limite ce qu'un abonné peut consommer par tranche de 5 heures et par semaine : Scout s'arrête à 80 % de chaque limite, pour vous en laisser. Vous pouvez changer ces deux pourcentages.
- **Correct avec les sites.** Il se présente, respecte `robots.txt` (le fichier où un site indique ce qu'un robot peut lire), va lentement et s'arrête au premier refus. Il écarte les sites dont les conditions interdisent les robots ou l'extraction. Il ne contourne aucune protection.
- **Honnête.** Une information absente est affichée comme absente.

## Documentation

| Document | Contenu |
|---|---|
| [Installation](docs/installation.md) | Installer Scout, le mettre à jour, l'enlever |
| [Utiliser Scout](docs/guides/utiliser.md) | De l'installation au premier tri, puis au quotidien |
| [Recevoir les alertes](docs/guides/alertes.md) | Leboncoin, SeLoger, PAP et Bien'ici : une adresse réservée, à brancher une fois |
| [Envoyer une annonce](docs/guides/extension.md) | L'extension du navigateur : un clic, et l'annonce affichée arrive dans Scout |
| [Cadrage](docs/cadrage.md) | Le projet, les décisions, les questions ouvertes, les risques |
| [Critères](docs/criteres.md) | Tout ce que l'on pourra demander à Scout |
| [Sources](docs/sources.md) | Les sites étudiés, le cadre légal, les règles de collecte |
| [Repères techniques](docs/reperes.md) | Site par site, où sont les annonces et ce qui surprend dans les pages |
| [Architecture](docs/architecture.md) | Les deux moitiés, la boucle, le garde-fou, les données |
| [Design](docs/design.md) | Les règles du tableau de bord : signes, couleurs, textes, accessibilité |
| [Jalons](docs/roadmap.md) | Ce qui sera livré, dans quel ordre |

## Contribuer

Le plus utile en ce moment : essayez `scout demo`, puis dites dans un [ticket](https://github.com/G-RELIQUET/Scout/issues) ce qui vous a gêné. Les avis sur les critères et les sources comptent aussi. Voir [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[AGPL-3.0](LICENSE). Scout s'inspire de [Sellbird](https://github.com/ethanplusai/sellbird), sans en reprendre le code. Il n'est affilié ni à Anthropic, ni aux sites d'annonces cités.
