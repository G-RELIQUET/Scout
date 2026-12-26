# Sources d'annonces

Où Scout trouve les annonces, comment, et ce qu'il s'interdit. Relevés effectués le 23 décembre 2026 avec un robot déclaré comme tel, en HTTP simple.

## En bref

- **Dix-huit réseaux d'agences et de notaires sont lisibles, sans clause contre les robots ni l'extraction.** Ils publient la liste de leurs annonces et leurs fiches s'ouvrent sans navigateur : plus de 300 000 annonces, doublons compris. Un dix-neuvième, ERA, attend la lecture de ses conditions.
- **Une partie des agences locales aussi.** Sur 100 sites d'agences indépendantes d'un même département, 29 affichent prix et surface dans une page lisible telle quelle.
- **Les grands portails passent par l'utilisateur.** Scout lit les alertes e-mail que Leboncoin, SeLoger et d'autres envoient. Une extension de navigateur lui transmet l'annonce affichée à l'écran.
- **Neuf sites interdisent l'extraction par écrit.** Scout ne les relève pas sans leur accord.

## Comment Scout élargit sa couverture

Le but est de voir le plus d'annonces possible. Scout y arrive en multipliant les sources, jamais en forçant un site.

1. **Toutes les sources en même temps.** Une seule requête à la fois par site, mais tous les sites en parallèle. Au plafond de 300 pages, une source prend un quart d'heure ; vingt sources lancées ensemble aussi.
2. **Les agences locales trouvées d'office.** OpenStreetMap recense les agences autour de la zone de recherche. Scout visite leurs sites et garde ceux qu'il a le droit et la capacité de lire.
3. **Les portails par leurs alertes**, relevées toutes les dix minutes, et par l'extension.
4. **Des demandes d'accord** aux réseaux qui interdisent les robots. Laforêt, Human Immobilier et Guy Hoquet totalisent environ 55 000 annonces.

## Cadre légal

Ce résumé n'est pas un avis juridique.

- **Droit du producteur de base de données.** Le producteur peut interdire l'extraction d'une partie substantielle de sa base. Il peut aussi interdire l'extraction « répétée et systématique » de parties non substantielles quand elle excède « manifestement les conditions d'utilisation normale » (article L.342-2 du code de la propriété intellectuelle, [cité par CMS](https://cms.law/fr/fra/news-information/arret-leboncoin-web-scraping-droit-sui-generis-sur-les-bases-de-donnees)).
- **Exceptions.** Une personne qui a légitimement accès à la base peut en extraire une partie non substantielle. L'exception pour usage privé d'une partie substantielle ne concerne que les bases **non électroniques** : elle ne couvre pas un site web (article L.342-3, lu dans sa [traduction](https://french-business-law.com/rench-legislation-art/article-l342-3-of-the-french-intellectual-property-code), à relire sur [Légifrance](https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000044365654)).
- **SeLoger contre Jinka.** Le 16 décembre 2025, la cour d'appel de Versailles a condamné Jinka à 60 000 € de dommages et intérêts et ordonné l'arrêt des extractions. Jinka faisait valoir qu'il renvoyait vers l'annonce d'origine ([Monimmeuble](https://monimmeuble.com/actualite/scraping-dannonces-immobilieres-la-justice-divise-la-french-tech)).
- **Leboncoin contre Entreparticuliers.** En 2021, la cour d'appel de Paris a jugé que le but poursuivi par celui qui extrait est sans incidence (CMS, lien ci-dessus).

Scout diffère de ces services sur trois points : il tourne chez un particulier, pour sa seule recherche, et ne remet rien à la disposition du public. Rien ne dit qu'un juge en tiendrait compte. Les règles suivantes limitent le risque sans le supprimer.

**À faire vérifier par un juriste avant la version 1.0** : la portée des clauses générales de propriété intellectuelle citées plus bas, l'exception de fouille de textes et de données, et le statut de l'extension de navigateur sur les grands portails.

## Règles que le code impose à toutes les sources

1. **N'ouvrir que les fiches utiles.** Le tri par ville et par type se fait sur l'adresse de la page, avant toute ouverture. Exemple mesuré : pour les maisons de Loire-Atlantique, 2 500 fiches sur les 208 387 annonces des cinq premiers réseaux, soit un peu plus de 1 %.
2. **Se présenter honnêtement.** Un nom de robot fixe, avec un lien vers le projet. Jamais de faux navigateur.
3. **Respecter `robots.txt`**, relu chaque jour.
4. **Respecter les conditions d'utilisation.** Une clause contre les robots ou l'extraction ferme la source.
5. **Aller lentement.** Une requête à la fois par site, trois secondes d'écart au minimum, plafond quotidien de pages.
6. **S'arrêter au premier refus.** Code 403 ou 429, captcha, demande de connexion : la source passe en pause et le tableau de bord l'affiche.
7. **Garder peu.** Les faits utiles, la description et le lien. Aucune photo copiée. Téléphones et e-mails sont retirés avant tout enregistrement, y compris dans ce que l'extension envoie.
8. **Ne rien mettre en commun** entre utilisateurs.

Le projet n'accepte donc ni résolution de captcha, ni imitation de navigateur, ni rotation d'adresses IP, ni API privée d'application mobile.

## Voies d'accès

| Voie | Principe | Pour | Jalon |
|---|---|---|---|
| Plan de site | Le site publie la liste de ses annonces pour les robots. Scout compare avec ce qu'il connaît déjà | Réseaux dont l'adresse des fiches indique la ville | 2 et 6 |
| Page de ville | Lecture de la page publique d'une commune, quand l'adresse de la fiche ne dit pas où est le bien | Century 21, ERA, Propriétés-privées, 3G Immo, Cimm | 6 |
| Lecture générique | Un lecteur par logiciel de site, puis Claude en dernier recours | Agences locales | 6 |
| Alerte e-mail | L'utilisateur crée ses alertes sur le portail. Scout lit ces e-mails, et eux seuls | Leboncoin, SeLoger, PAP, Bien'ici | 5 |
| Extension de navigateur | L'utilisateur clique, l'extension envoie à Scout l'annonce affichée. Elle n'ouvre aucune page d'elle-même | Tout site | 5 |
| Copier-coller | L'utilisateur colle le texte d'une annonce | Tout site | 5 |

Un e-mail d'alerte contient moins d'informations qu'une fiche. L'annonce arrive donc incomplète, avec des critères « à vérifier ». L'extension ou le copier-coller la complètent. Scout n'ouvre jamais lui-même la page d'un grand portail et ne suit aucun lien d'un e-mail.

## Alertes e-mail et accès à la messagerie

**Scout ne demande pas l'accès à votre boîte personnelle.** Un mot de passe de messagerie ouvre toute la boîte, même si le programme promet de n'y lire qu'un dossier. La protection solide consiste à lui donner une boîte qui ne contient rien d'autre que des alertes.

| Option | Comment | Ce que Scout voit |
|---|---|---|
| **Adresse dédiée** (conseillée) | Créer une adresse gratuite et l'indiquer aux portails pour recevoir les alertes | Les alertes |
| **Transfert automatique** | Garder ses comptes actuels. Un filtre de votre messagerie envoie les seuls e-mails des portails vers l'adresse dédiée ([exemple avec Gmail](https://support.google.com/mail/answer/10957)) | Les alertes |
| **Sans messagerie** | Extension de navigateur ou copier-coller | L'annonce que vous lui envoyez |

En pratique :

- La connexion est chiffrée et en lecture seule. Aucun e-mail n'est modifié ni supprimé.
- Le mot de passe reste sur votre ordinateur, dans le trousseau du système.
- Gmail demande un « mot de passe d'application », donc la validation en deux étapes ([aide Google](https://support.google.com/accounts/answer/185833)).
- Outlook.com ne conviendra pas à la première version : Microsoft n'y accepte plus la connexion par simple mot de passe ([aide Microsoft](https://support.microsoft.com/en-us/outlook/settings-for-imap4-access-to-microsoft-personal-email-accounts)).

## État des sources

**Clause générale** signifie que le site interdit de reproduire ou d'exploiter son contenu sans accord, sans parler de robots ni d'extraction. Scout retient ces sources parce qu'il lit pour une seule personne, ne republie rien et ne garde, sur l'ordinateur de l'utilisateur, que les faits, la description et un lien. C'est l'appréciation du projet, pas un avis juridique.

« Date fiable : non » signifie que la date manque ou qu'elle est recalculée chaque jour pour toutes les annonces. Une annonce est donc nouvelle quand **son adresse n'a jamais été vue**, quelle que soit sa date. Au premier passage, tout est inconnu : ces annonces forment le « stock de départ » et ne sont pas présentées comme des nouveautés.

Plusieurs réseaux semblent recalculer leur plan une fois par jour. Il faut donc compter environ une journée pour voir une nouvelle annonce par cette voie.

### Première vague, jalon 2

La ville figure dans l'adresse des fiches.

| Source | Biens en vente | Date fiable | Contenu de la fiche | Conditions, lues le 23 décembre 2026 |
|---|---|---|---|---|
| **Safti**, source pilote | 45 043 | Oui | Données structurées, complétées par la fiche que la page donne à ses propres scripts | [Clause générale](https://www.safti.fr/mentions-legales) |
| IAD | 100 664 | Non | Données structurées, description coupée elle aussi. Tout est dans les données de la page | [Clause générale](https://www.iadfrance.fr/mentions-legales) |
| Orpi | 43 694 | Non | Pas de données structurées. Tout est dans les données de la page | [Clause générale](https://www.orpi.com/informations-legales/), usage « strictement personnel » |
| Foncia | 10 796 | Oui | Données structurées partielles. Tout est dans les données de la page | [Clause générale](https://fr.foncia.com/mentions-legales) |
| Citya | 8 190 | Non | Données structurées pour les maisons et les appartements seulement. L'essentiel est lu dans ce que la page affiche | [Clause générale](https://www.citya.com/conditions-generales-utilisation), usage « personnel et privé ». `robots.txt` autorise la lecture par une IA (`ai-input=yes`) |

Maisons, appartements, terrains et immeubles, comptés dans les plans de site du 23 décembre 2026. Les parkings, les locaux et les locations que ces fichiers contiennent aussi ne sont pas comptés.

### Deuxième vague, jalon 6

Comptage automatique et une seule fiche ouverte par site : à confirmer au moment de brancher chaque source.

| Source | Annonces listées | Ville dans l'adresse | Date fiable | Contenu de la fiche | Conditions, lues le 23 décembre 2026 |
|---|---|---|---|---|---|
| Immonot (notaires) | 23 913 ventes | Oui | À vérifier | Données structurées | [Copie autorisée](https://www.immonot.com/mentions-legales-immonot-notariat-services.html) « pour les besoins personnels de l'utilisateur » |
| Expertimo | 13 117 | Oui | Non | Données structurées complètes | [Clause générale](https://www.expertimo.com/mentions-legales) |
| Mégagence | 8 301 | Oui | Oui | Texte visible | [Clause générale](https://www.megagence.com/mentions-legales) |
| Arthurimmo | 7 340 | Oui | Oui | Texte visible | [Clause générale](https://www.arthurimmo.com/legal,mentions.htm) |
| Espaces Atypiques | Non fiable : la liste contient sans doute des biens vendus | Oui | Oui | Texte visible | [Clause générale](https://www.espaces-atypiques.com/mentions-legales/) |
| KW France | 1 440 | Oui | Non | Données structurées | [Clause générale](https://www.kwfrance.com/fr/mentions-legales,113) |
| Le Tuc | 1 523 | Oui | Oui | Texte visible | [Clause générale](https://www.letuc.com/mentions-legales) |
| Noovimo | 1 273 | Oui | Oui | Données structurées | [Clause générale](https://www.noovimo.fr/mentions-legales) |
| Giboire | 377 | Oui | Oui | Données structurées | [Clause générale](https://www.giboire.com/mentions-legales/) |
| Century 21 | 34 992 ventes | Non | Oui | Texte visible | [Clause générale](https://www.century21.fr/fiches/mentions/) |
| Propriétés-privées | 17 888 | Non | Non | Texte visible | [Clause générale](https://www.proprietes-privees.com/mentions-legales) |
| ERA | 11 690 ventes | Non | Non | Texte visible | À lire à la main : la page est fermée aux robots |
| 3G Immo | 6 556 | Non | Oui | Données structurées complètes | [Clause générale](https://3gimmo.com/mentions-legales) |
| Cimm | 2 242 | Non | Oui | Texte visible | [Clause générale](https://cimm.com/page/mentions-legales) |

### Agences locales, jalon 6

Mesure faite en Loire-Atlantique, sur un tirage au sort.

| Étape | Résultat |
|---|---|
| Agences recensées dans OpenStreetMap | 627 |
| Sites d'agences indépendantes | 198 |
| Sites tirés au sort | 100 |
| Répondent en HTTP simple | 55 |
| Ont une liste d'annonces repérable | 43 |
| Affichent prix et surface dans une fiche | 29 |
| Refusent le robot | 2 |

Dix des 29 sites lisibles utilisent le même logiciel, La Boîte Immo : un lecteur par logiciel en couvre donc plusieurs d'un coup.

Personne ne lira les mentions légales de 200 agences. Scout y cherche les clauses courantes : robot, extraction, base de données, simple consultation. Il laisse la source inactive s'il en trouve une, ou s'il ne trouve pas de mentions légales. Ce contrôle peut en manquer.

Sur une trentaine de réseaux et de sites dont les conditions ont été lues, neuf interdisent l'extraction. À proportion égale, il resterait environ une agence indépendante sur cinq, soit une quarantaine dans ce département.

### Grands portails, jalon 5

Scout lira d'abord les alertes de Leboncoin, SeLoger, PAP et Bien'ici. Pour les autres portails, l'extension ou le copier-coller prennent le relais.

| Source | Constat | Voie |
|---|---|---|
| Leboncoin | `robots.txt` : « It's forbidden to use search robots or other automatic methods » | Alerte e-mail, [documentée par le site](https://assistance.leboncoin.info/hc/fr/articles/360000969319-Comment-programmer-des-alertes-et-notifications-de-nouvelles-annonces-publi%C3%A9es), et extension |
| SeLoger, Logic-Immo | Recherche et API internes interdites aux robots. Même groupe que dans l'affaire Jinka | Alerte e-mail, [présentée par le site](https://edito.seloger.com/node/23683), et extension |
| Bien'ici | Recherches filtrées interdites aux robots | Alerte e-mail, citée dans son [aide](https://www.bienici.com/besoin-d-aide), et extension |
| PAP | Agrégateurs exclus, requêtes refusées (403) | Alerte e-mail, proposée sur ses [pages d'annonces](https://www.pap.fr/annonce/vente-immobiliere), et extension |
| ParuVendu | Pas de liste d'annonces à l'adresse habituelle | Alerte e-mail, [documentée par le site](https://www.paruvendu.fr/aide/comment-creer-alerte-email-28/), et extension |
| Figaro Immobilier, Ouest-France Immo | Requêtes refusées (403) | Alerte e-mail à vérifier, extension |

Deux vérifications restent à faire à la main, car ces sites refusent les robots :

- le contenu et la fréquence des alertes, avec de vrais e-mails ;
- ce que disent les conditions de Leboncoin, SeLoger, Bien'ici et PAP d'une extension qui copie l'annonce affichée. Si un site l'interdit, l'extension y sera désactivée.

### En attente d'un accord

Ces sites se lisent techniquement, mais leurs conditions l'interdisent. Les nombres sont des ordres de grandeur, comptés automatiquement.

| Source | Annonces listées | Clause |
|---|---|---|
| Laforêt | 23 364 ventes | [Usage limité](https://www.laforet.com/mentions-legales) à la « pure consultation » |
| Human Immobilier | 20 634 | [Interdit](https://www.human-immobilier.fr/mentions-legales/) « l'extraction et la réutilisation de la totalité ou d'une partie du contenu » de ses bases |
| Guy Hoquet | 11 335 ventes | [Interdit](https://www.guy-hoquet.com/conditions-generales-utilisation) d'« utiliser un robot […] pour accéder au Site à quelque fin que ce soit » |
| Lesiteimmo | 10 879 dans 7 fichiers sur 94 | [Interdit](https://www.lesiteimmo.com/cgu-politique-de-confidentialite-cookies) d'« extraire » et de « conserver même de façon temporaire les données » |
| Procivis | 8 567 | [Interdit](https://www.procivis.fr/mentions-legales) d'« extraire, reproduire, modifier, commercialiser tout ou partie du Site » |
| FNAIM | 6 688 dans 7 fichiers sur 26 | [Interdit](https://www.fnaim.fr/4-mentions-legales.htm) « toute extraction ou réutilisation de tout ou partie de cette base de données » |
| Sextant | 2 949 | [Interdit](https://www.sextantfrance.fr/conditions-generales-d-utilisation/) l'utilisation de ses données « au sein d'une base de données » |
| Superimmo | Non comptées | [Interdit](https://www.superimmo.com/mentions-legales) d'« utiliser un robot, notamment d'exploration (spider) » |
| Square Habitat | Non comptées | [Interdit](https://www.squarehabitat.fr/conditions-generales-utilisation) toute « extraction » et la fouille de données |

### À étudier

| Source | Point à éclaircir |
|---|---|
| RE/MAX | 5 680 annonces dans 7 fichiers sur 353, page légale introuvable |
| Swixim | 2 315 annonces dans 7 fichiers sur 351, aucune clause trouvée |
| Barnes | Liste en plusieurs langues, doublons à écarter |
| Repimmo, Dr House Immo | Agrégateur pour l'un, listes de pages de recherche pour l'autre |
| Notaires de France | Page construite par script, aucune annonce dans le HTML |
| Stéphane Plaza, Nestenn, L'Adresse, Blot, Liberkeys | Pas de liste d'annonces à l'adresse habituelle |
| Green-Acres, A Vendre A Louer | Liste d'annonces non trouvée ou pages non testées |

### Fermées

Efficity ferme son `robots.txt` aux robots qui ne figurent pas dans sa liste. Capifrance, Optimhome, EtreProprio, Résidences-immobilier, Maisons et Appartements et Nexity refusent les requêtes (403).

### Repères techniques

Où se trouve la liste des annonces, et à quoi ressemble l'adresse d'une fiche. Certains fichiers mêlent fiches, pages de ville et locations : ne garder que les adresses de cette forme.

| Source | Liste des annonces | Adresse d'une fiche |
|---|---|---|
| Safti | Un fichier par type : `/sitemaps/sitemap.annonce.{type}.disponible.xml`, pour maison, appartement, terrain et immeuble. Ignorer les fichiers `vendu` | `/annonces/achat/{type}/{ville}-{cp}/{id}` |
| IAD | Un fichier par type : `/sitemap/fr/ads/{type}.xml`, pour `house`, `apartment`, `land` et `building` | `/annonce/{type}-vente-{n}-pieces-{ville}-{m2}m2/r{id}`. Les pièces et la surface manquent parfois |
| Orpi | `/sitemap-biens-a-vendre.xml` | `/annonce-vente-{type}-t{n}-{ville}-{cp}-{uuid}/`. Les pièces et le code postal manquent parfois |
| Foncia | `fr.foncia.com/achat-annonce.xml` | `/achat/{ville}-{cp ou département}/{type}/{id}.htm` |
| Citya | `/sitemap.vente.xml` | `/annonces/vente/{type}/{ville}-{cp ou code Insee}/{ref}` |
| Immonot | `/sitemap.xml`, puis les fichiers de `/sitemap/annonce_detail_ancien/` | `/immobilier-notaire/detail/{ref}/{type}-a-vendre-{cp}-{ville}-{departement}.html` |
| Expertimo | `/sitemap.xml?part=annonces-achat` | `/achat-immobilier/annonce/{id}-{type}-{n}-pieces-{ville}` |
| Mégagence | `/sitemap.xml` | `/annonces/achat/{type}/{ville}-{cp}/{id}` |
| Arthurimmo | `/sitemap.xml` | `/annonces/achat/{type}/{ville}-{cp}/{id}.htm` |
| Espaces Atypiques | `/sitemap_index.xml`, puis `/vente-sitemap.xml` et suivants | `/ventes/{cp}-{ville}-{titre}-{id}/` |
| KW France | `/sitemap.xml` | `/vente/{type}-{n}-pieces-{ville}-{cp},{ref}` |
| Le Tuc | `/sitemap.xml` | `/vente/{departement}/{n}-{ville}/{type}/t{n}/{id}-{titre}/` |
| Noovimo | `/sitemap.xml` | `/biens-a-vendre/{id}-{type}-{n}-pieces-{ville}` |
| Giboire | `/estate-sitemap.xml` et suivants | `/achat/{type}/{ville}/{type}-t{n}-{ville}-{id}/` |
| Century 21 | `/sitemap-vente_detail.xml` | `/trouver_logement/detail/{id}/` |
| Propriétés-privées | `/sitemap.xml` | `/annonces/{ref}` |
| ERA | `/sitemap/sitemap_silo_achat_biens.xml` | `/annonces/{id}` |
| 3G Immo | `/sitemap-main.xml` | `/annonce/{id}` |
| Cimm | `/sitemap.xml` | `/bien/{titre}-p{id}` |

Ce qui surprend sur les cinq réseaux de la première vague :

- **Safti.** Quelques locations se glissent dans les fichiers de vente. Les données structurées coupent la description après 300 caractères, ne comptent pas les salles d'eau et, pour un terrain, donnent sa surface comme « habitable ». L'exposition, la position et les mentions « vendu » et « sous compromis » ne sont que dans la fiche donnée aux scripts de la page (`"annonce":`). Une annonce retirée mène à `/bien-indisponible`, une adresse que son `robots.txt` ferme : Scout ne la demande pas, et sait ainsi que l'annonce n'est plus là. Seule la description dit si une maison est individuelle ou mitoyenne.
- **IAD.** L'adresse donne la ville sans code postal : « saint-denis » peut désigner plusieurs communes, et toutes sont gardées jusqu'à l'ouverture de la fiche. Environ 530 adresses nomment un lieu-dit que Scout ne reconnaît pas. La date est la même pour toutes les annonces. La fiche complète est dans `__NUXT_DATA__`, une liste où chaque valeur est désignée par son rang ; sans elle, Scout lit l'essentiel dans les données structurées. Une annonce sous compromis reste en ligne. Le champ `isContractSigned` le dit, sauf quand le conseiller ne l'écrit que dans son texte (« Sous compromis »). La position est parfois celle d'une autre région : elle n'est gardée qu'à moins de 30 km de la commune. Pour un immeuble, la surface donnée est la surface brute. Une caractéristique signale parfois une maison mitoyenne (`joint-ownership-side`). Une photo ne s'affiche que si son adresse donne une taille (`?format=auto&width=1170`).
- **Orpi.** Les données sont dans l'attribut `data-estate` d'un élément de la page. Elles contiennent les coordonnées des agents, que Scout ne garde pas. L'heure du fichier change à chaque requête. Une case à « faux » peut n'avoir jamais été remplie : seul « vrai » compte. Les stationnements et les programmes neufs sont laissés de côté, car chaque logement d'un programme a déjà sa propre annonce. `subType` dit si une maison est individuelle (`detached`) ou mitoyenne (`terraced`, `end_of_terrace`, `semi_detached`). Une maison de ville (`townhouse`) peut être l'un ou l'autre : Scout ne tranche pas. Aucune fiche vue ne donne de montant aux charges de copropriété (`condoCharge`), ni ne dit si elles sont par mois ou par an : Scout les laisse de côté. Un bien vendu reste souvent en ligne, et aucun champ ne le dit : c'est la description qui commence par « VENDU », « _ VENDU _ » ou « Sous compromis ». Un quart des fiches relevées le 23 décembre 2026 étaient dans ce cas. Une mention écrite seulement sur une photo, comme « Offre acceptée », échappe à Scout.
- **Foncia.** Les données sont dans l'élément `serverApp-state`. Seule une caractéristique marquée « disponible » compte : le site écrit « Non » pour le jardin de maisons dont la description en vante un. Une adresse sur cinq donne le département au lieu du code postal. `disponibilite` à « faux » s'affiche « Vendu loué ». `mitoyennete` ne compte qu'à « vrai ». Une page « Bien indisponible » peut venir d'une panne : elle ne suffit pas à dire l'annonce retirée. Le site refuse que ses photos s'affichent ailleurs que sur ses pages : Scout ne garde que leur nombre.
- **Citya.** 5 442 des 14 166 adresses du fichier mènent à une page de ville. Le nombre placé après la ville est un code postal ou, une fois sur quatre, un code Insee. Un immeuble ou un terrain vendu mais encore en ligne n'est pas reconnu : rien ne le dit dans les pages vues. Seule la description donne le nombre de chambres et dit si une maison est individuelle ou mitoyenne.

## Données publiques

Toutes gratuites et sans clé.

| Donnée | Service | Réponse au test |
|---|---|---|
| Communes, codes postaux | `geo.api.gouv.fr` | Oui |
| Adresse vers coordonnées | Géoplateforme de l'IGN | Oui |
| Temps de trajet en voiture | Géoplateforme de l'IGN, isochrones | Oui |
| Prix des ventes passées | DVF, un fichier par commune sur `files.data.gouv.fr` | Oui |
| Risques | Géorisques | Oui |
| Diagnostics énergétiques | ADEME | Oui |
| Agences immobilières d'une zone | OpenStreetMap, service Overpass | Oui |

DVF ne couvre ni l'Alsace-Moselle ni Mayotte. Croiser le DPE d'une annonce avec la base de l'ADEME permettrait parfois de retrouver l'adresse exacte d'un vendeur. Scout ne le fait pas.

## Ajouter une source

Conditions à remplir, à joindre à la demande d'ajout :

- [ ] `robots.txt` autorise les adresses utilisées
- [ ] Les conditions d'utilisation ont été lues : lien, date, passage concerné
- [ ] Elles n'interdisent ni les robots ni l'extraction
- [ ] Les pages sont publiques, sans compte
- [ ] Le site répond au robot déclaré de Scout, en HTTP simple
- [ ] Une de ses photos s'affiche depuis le tableau de bord. Sinon, ne garder que leur nombre (`photo_count`)
- [ ] Le titre n'est gardé que si quelqu'un l'a écrit pour ce bien. « Maison 5 pièces 120 m² à Nantes », que le site fabrique avec des informations déjà lues, est laissé vide : Scout en compose un
- [ ] Un exemple **inventé** reproduit la structure de la page, avec son test

Une source dit seulement où chercher et comment lire. Le rythme, `robots.txt`, les refus et la base sont gérés pour elle. Le contrat complet est dans `scout/search/sources/base.py` :

```python
class Source(Protocol):
    info: SourceInfo  # key, name, home page, kinds of property it publishes

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        """Every listing now for sale that a search may want. Opens no listing page.
        All or nothing: a missing file raises, or its listings would pass for withdrawn."""

    def read_address(self, url: str) -> ListingDraft | None:
        """What the address of a listing says of it. None for any other address."""

    def read_page(self, page: Page) -> ListingDraft:
        """The whole listing, read without AI. What the page does not say is left out."""
```

La plupart des réseaux publient un plan de site. Il suffit alors de dire où sont ses fichiers, comment lire une adresse et comment lire une page. Partir de `scout/search/sources/safti.py`, puis ajouter la source à la liste de `scout/search/sources/__init__.py`.
