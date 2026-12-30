# Sources d'annonces

Où Scout trouve les annonces, comment, et ce qu'il s'interdit. Relevés effectués du 23 au 26 décembre 2026 avec un robot déclaré comme tel, en HTTP simple.

## En bref

- **Scout lit dix-sept réseaux d'agences et de notaires**, sans clause contre les robots ni l'extraction. Ils publient la liste de leurs annonces et leurs fiches s'ouvrent sans navigateur : plus de 300 000 annonces, doublons compris. Un dix-huitième, ERA, attend la lecture de ses conditions.
- **Une partie des agences locales aussi.** En Loire-Atlantique, Scout lit 43 des 176 sites d'agences indépendantes de son annuaire : presque tous ceux qui affichent leurs prix et le permettent. Les autres refusent les robots, l'interdisent par écrit ou ne répondent pas.
- **Les grands portails passent par l'utilisateur.** Scout lit les alertes e-mail que Leboncoin, SeLoger et d'autres envoient. Une extension de navigateur lui transmet l'annonce affichée à l'écran.
- **Neuf sites interdisent l'extraction par écrit.** Scout ne les relève pas sans leur accord.

## Comment Scout élargit sa couverture

Le but est de voir le plus d'annonces possible. Scout y arrive en multipliant les sources, jamais en forçant un site.

1. **Toutes les sources en même temps.** Une seule requête à la fois par site, mais tous les sites en parallèle. Au plafond de 300 pages, une source prend un quart d'heure ; vingt sources lancées ensemble aussi.
2. **Les agences locales trouvées d'office.** Scout est livré avec un annuaire de 3 719 sites d'agences, tiré d'OpenStreetMap. Il visite ceux qui sont autour de la zone de recherche, et garde ceux qu'il a le droit et la capacité de lire.
3. **Les portails par leurs alertes**, relevées toutes les dix minutes, et par l'extension : un clic sur l'annonce affichée.
4. **Des demandes d'accord** aux réseaux qui interdisent les robots. Laforêt, Human Immobilier et Guy Hoquet totalisent environ 55 000 annonces.

## Cadre légal

Ce résumé n'est pas un avis juridique.

- **Droit du producteur de base de données.** Le producteur peut interdire l'extraction d'une partie substantielle de sa base. Il peut aussi interdire l'extraction « répétée et systématique » de parties non substantielles quand elle excède « manifestement les conditions d'utilisation normale » (article L.342-2 du code de la propriété intellectuelle, [cité par CMS](https://cms.law/fr/fra/news-information/arret-leboncoin-web-scraping-droit-sui-generis-sur-les-bases-de-donnees)).
- **Exceptions.** Une personne qui a légitimement accès à la base peut en extraire une partie non substantielle. L'exception pour usage privé d'une partie substantielle ne concerne que les bases **non électroniques** : elle ne couvre pas un site web (article L.342-3, lu dans sa [traduction](https://french-business-law.com/rench-legislation-art/article-l342-3-of-the-french-intellectual-property-code), à relire sur [Légifrance](https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000044365654)).
- **SeLoger contre Jinka.** Le 16 décembre 2025, la cour d'appel de Versailles a condamné Jinka à 60 000 € de dommages et intérêts et ordonné l'arrêt des extractions. Jinka faisait valoir qu'il renvoyait vers l'annonce d'origine ([Monimmeuble](https://monimmeuble.com/actualite/scraping-dannonces-immobilieres-la-justice-divise-la-french-tech)).
- **Leboncoin contre Entreparticuliers.** En 2021, la cour d'appel de Paris a jugé que le but poursuivi par celui qui extrait est sans incidence (CMS, lien ci-dessus).

Scout diffère de ces services sur trois points : il tourne chez un particulier, pour sa seule recherche, et ne remet rien à la disposition du public. Rien ne dit qu'un juge en tiendrait compte. Les règles suivantes limitent le risque sans le supprimer.

**À faire vérifier par un juriste avant la version 1.0** : la portée des clauses générales de propriété intellectuelle citées plus bas, celle d'une phrase qui rappelle la loi sur les bases de données sans rien interdire de plus, l'exception de fouille de textes et de données, et le statut de l'extension de navigateur sur les grands portails.

## Règles que le code impose à toutes les sources

1. **N'ouvrir que les fiches utiles.** Le tri par ville et par type se fait sur l'adresse de la page, avant toute ouverture. Exemple mesuré : pour les maisons de Loire-Atlantique, 2 500 fiches sur les 208 387 annonces des cinq premiers réseaux, soit un peu plus de 1 %. Une agence locale a peu de biens, presque tous dans son secteur : Scout ouvre aussi ceux dont l'adresse ne dit pas la ville.
2. **Se présenter honnêtement.** Un nom de robot fixe, avec un lien vers le projet. Jamais de faux navigateur.
3. **Respecter `robots.txt`**, relu chaque jour.
4. **Respecter les conditions d'utilisation.** Une clause contre les robots ou l'extraction ferme la source. L'adresse des réseaux fermés et des grands portails est écrite dans le code (`scout/search/closed.py`) : aucune requête ne part vers eux, même pour lire leur `robots.txt`. Les conditions des réseaux se relisent à la main avant chaque version publiée, celles des agences locales chaque mois, par des règles.
5. **Respecter les réserves sur l'IA.** Un site peut dire dans son `robots.txt` ce qu'il permet de faire de ses textes ([Content Signals](https://contentsignals.org)). S'il ne veut pas qu'une IA les lise (`ai-input=no`, ou un `robots.txt` fermé à `Claude-User`), Scout ne les donne pas à Claude. S'il n'en permet qu'un usage limité (`use=reference`), Scout n'en montre en plus que les premières lignes, avec une photo et le lien, et ne cite rien de la suite. Le tableau de bord le dit à côté de l'annonce. Ces réserves restent quand Scout ne suit plus le site.
6. **Aller lentement.** Une requête à la fois par site, trois secondes d'écart au minimum, plafond quotidien de pages. Les listes affichées page par page comptent aussi, pour moitié au plus : passé cette moitié, Scout ne commence plus de liste, mais finit celle en cours.
7. **S'arrêter au premier refus.** Code 403 ou 429, captcha, demande de connexion : la source passe en pause et le tableau de bord l'affiche.
8. **Garder peu.** Les faits utiles, la description et le lien. Aucune photo copiée. Téléphones et e-mails sont retirés avant tout enregistrement, y compris dans ce que l'extension envoie.
9. **Ne rien mettre en commun** entre utilisateurs.

Le projet n'accepte donc ni résolution de captcha, ni imitation de navigateur, ni rotation d'adresses IP, ni API privée d'application mobile.

## Voies d'accès

| Voie | Principe | Pour | Jalon |
|---|---|---|---|
| Plan de site | Le site publie la liste de ses annonces pour les robots. Scout compare avec ce qu'il connaît déjà | Réseaux dont l'adresse des fiches indique la ville | 2 et 6 |
| Page de ville | Lecture de la page publique d'une commune, quand l'adresse de la fiche ne dit pas où est le bien | Century 21, Cimm | 6 |
| Lecture générique | Un lecteur par logiciel de site, puis un lecteur qui reconnaît seul où sont les annonces | Agences locales | 6 |
| Alerte e-mail | L'utilisateur crée ses alertes sur le portail. Scout lit ces e-mails, et eux seuls | Leboncoin, SeLoger, PAP, Bien'ici | 5 |
| Extension de navigateur | L'utilisateur clique, l'extension envoie à Scout l'annonce affichée. Elle n'ouvre aucune page d'elle-même | Tout site, sauf ceux dont les conditions interdisent la copie | 5 |
| Copier-coller | L'utilisateur colle le texte d'une annonce | Les mêmes | 5 |

Un e-mail d'alerte contient moins d'informations qu'une fiche. L'annonce arrive donc incomplète, avec des critères « à vérifier ». L'extension ou le copier-coller la complètent. Scout n'ouvre jamais lui-même la page d'un grand portail et ne suit aucun lien d'un e-mail.

## Alertes e-mail et accès à la messagerie

**Scout ne demande pas l'accès à votre boîte personnelle.** Un mot de passe de messagerie ouvre toute la boîte, même si le programme promet de n'y lire qu'un dossier. La protection solide consiste à lui donner une boîte qui ne contient rien d'autre que des alertes.

| Option | Comment | Ce que Scout voit |
|---|---|---|
| **Adresse dédiée** (conseillée) | Créer une adresse gratuite et l'indiquer aux portails pour recevoir les alertes | Les alertes |
| **Redirection automatique** | Garder ses comptes actuels. Un filtre de votre messagerie envoie les seuls e-mails des portails vers l'adresse dédiée ([exemple avec Gmail](https://support.google.com/mail/answer/10957)). Choisir « rediriger » plutôt que « transférer » quand les deux existent : un message transféré porte votre adresse, et Scout n'y reconnaît plus le site | Les alertes |
| **Sans messagerie** | Extension de navigateur ou copier-coller | L'annonce que vous lui envoyez |

En pratique :

- La connexion est chiffrée et en lecture seule. Aucun e-mail n'est modifié ni supprimé, ni même marqué comme lu.
- Des messages que les portails n'ont pas envoyés, Scout ne demande que l'expéditeur, la date et la taille : jamais le contenu.
- Le mot de passe reste sur votre ordinateur, dans le trousseau du système. Scout ne l'écrit nulle part ailleurs : sans trousseau, il refuse de le prendre.
- Gmail demande un « mot de passe d'application », donc la validation en deux étapes ([aide Google](https://support.google.com/accounts/answer/185833)).
- Yahoo, iCloud, Orange, Free, La Poste et GMX conviennent aussi : le [guide](guides/alertes.md#avec-une-autre-messagerie) dit quoi y activer. SFR et Bouygues, sans doute : leur aide n'en dit rien, et personne ne l'a encore essayé. Pour une autre messagerie, Scout demande le nom de son serveur.
- Outlook et Hotmail ne conviennent pas : Microsoft n'y accepte plus la connexion par simple mot de passe ([aide Microsoft](https://support.microsoft.com/en-us/outlook/settings-for-imap4-access-to-microsoft-personal-email-accounts)). Proton non plus : sa boîte ne s'ouvre que par son propre logiciel, dans sa formule payante.

## État des sources

**Clause générale** signifie que le site interdit de reproduire ou d'exploiter son contenu sans accord, sans parler de robots ni d'extraction. Scout retient ces sources parce qu'il lit pour une seule personne, ne republie rien et ne garde, sur l'ordinateur de l'utilisateur, que les faits, la description et un lien. C'est l'appréciation du projet, pas un avis juridique.

« Date fiable : non » signifie que la date manque ou qu'elle est recalculée chaque jour pour toutes les annonces. Une annonce est donc nouvelle quand **son adresse n'a jamais été vue**, quelle que soit sa date. Au premier passage, tout est inconnu : ces annonces forment le « stock de départ » et ne sont pas présentées comme des nouveautés.

Plusieurs réseaux semblent recalculer leur plan une fois par jour. Il faut donc compter environ une journée pour voir une nouvelle annonce par cette voie.

Beaucoup de sites laissent dans leur liste des biens déjà vendus, que seule leur fiche signale. Scout ouvre donc ces pages pour rien une fois, puis ne les rouvre qu'une fois par mois si le bien était déjà vendu le premier jour.

### Première vague, jalon 2

| Source | Biens en vente | Date fiable | Contenu de la fiche | Conditions, lues le 23 décembre 2026 |
|---|---|---|---|---|
| **Safti**, source pilote | 45 043 | Oui | Données structurées, complétées par la fiche que la page donne à ses propres scripts | [Clause générale](https://www.safti.fr/mentions-legales) |
| IAD | 100 664 | Non | Données structurées, description coupée elle aussi. Tout est dans les données de la page | [Clause générale](https://www.iadfrance.fr/mentions-legales) |
| Orpi | 43 694 | Non | Pas de données structurées. Tout est dans les données de la page | [Clause générale](https://www.orpi.com/informations-legales/), usage « strictement personnel » |
| Foncia | 10 796 | Oui | Données structurées partielles. Tout est dans les données de la page | [Clause générale](https://fr.foncia.com/mentions-legales) |
| Citya | 8 190 | Non | Données structurées pour les maisons et les appartements seulement. L'essentiel est lu dans ce que la page affiche | [Clause générale](https://www.citya.com/conditions-generales-utilisation), usage « personnel et privé ». `robots.txt` autorise la lecture par une IA (`ai-input=yes`) |

Maisons, appartements, terrains et immeubles, comptés dans les plans de site du 23 décembre 2026. Les parkings, les locaux et les locations que ces fichiers contiennent aussi ne sont pas comptés.

### Deuxième vague, jalon 6

| Source | Biens en vente | Date fiable | Contenu de la fiche | Conditions, lues le 23 décembre 2026 |
|---|---|---|---|---|
| Century 21 | 34 896 | Non | Texte affiché | [Clause générale](https://www.century21.fr/fiches/mentions/) |
| Immonot (notaires) | 23 357 | Non | Données structurées pour l'essentiel, texte affiché pour le reste | [Copie autorisée](https://www.immonot.com/mentions-legales-immonot-notariat-services.html) « pour les besoins personnels de l'utilisateur » |
| Espaces Atypiques | Environ 15 000 dans la liste, dont la moitié déjà vendus | Oui | Données structurées, complétées par le texte affiché | [Clause générale](https://www.espaces-atypiques.com/mentions-legales/) |
| Propriétés-privées | 13 359 | Non | Tout est dans les données de la page | [Clause générale](https://www.proprietes-privees.com/mentions-legales) |
| Expertimo | 12 346 | Oui, sauf deux jours où le site a tout repris | Données structurées incomplètes. Le reste est dans les données de la page | [Clause générale](https://www.expertimo.com/mentions-legales) |
| Mégagence | 7 935 | Non | Texte affiché. `robots.txt` réserve les textes (`use=reference`) : Scout n'en montre que le début | [Clause générale](https://www.megagence.com/mentions-legales) |
| Arthurimmo | 6 914 | Non | Texte affiché. `robots.txt` ferme le site au robot d'entraînement de Claude (`Claudebot`), pas aux lecteurs comme Scout | [Clause générale](https://www.arthurimmo.com/legal,mentions.htm) |
| Cimm | 2 207 | Non | Texte affiché | [Clause générale](https://cimm.com/page/mentions-legales) |
| Le Tuc | 1 514 | Non | Texte affiché | [Clause générale](https://www.letuc.com/mentions-legales), base de données citée parmi les contenus protégés |
| Noovimo | 1 258 | Oui | Données structurées pour l'essentiel, texte affiché pour le reste | [Clause générale](https://www.noovimo.fr/mentions-legales), base de données citée parmi les contenus protégés |
| KW France | 1 232 | Oui | Tout est dans les données de la page | [Clause générale](https://www.kwfrance.com/fr/mentions-legales,113) |
| Giboire | 359 | Non | Données structurées | [Clause générale](https://www.giboire.com/mentions-legales/) |

Maisons, appartements, terrains et immeubles, comptés dans les listes du 25 décembre 2026.

Century 21 et Cimm ne disent pas la ville dans l'adresse de leurs fiches. Scout suit la liste entière du site, qui ne contient que des numéros, et fait une recherche par commune sur ses pages publiques, une fois par jour et par commune au plus. Le premier tour d'une grande zone prend donc quelques jours. Propriétés-privées non plus, mais une seule de ses pages porte la carte de tout le pays.

### Agences locales, jalon 6

Scout essaie chaque site de son annuaire autour de la zone de recherche, puis le classe. Tournée réelle du 26 décembre 2026, sur toute la Loire-Atlantique :

| Résultat | Sites |
|---|---|
| Lus | 43 |
| Conditions : une clause interdit les robots, l'extraction ou l'usage de la base de données | 41 |
| Conditions : aucune mention légale trouvée | 8 |
| Refusent le robot | 42 |
| Ne répondent pas, ou leur adresse mène ailleurs | 32 |
| Illisibles : aucun prix affiché, ou page dessinée par un script | 10 |
| **Total** | **176** |

Parmi les agences qui affichent leurs prix et le permettent, Scout en lit donc 43 et en manque quatre au plus. Sur 39 de ces 43 sites, prix et surface sont bien lus. Les quatre autres restent à surveiller : deux n'avaient que des biens vendus ou loués parmi les pages ouvertes, un donne mal ses chiffres, un n'a plus répondu ensuite.

Un lecteur commun reconnaît les annonces sans connaître le site : il en lit 31 à lui seul. Deux autres suivent un logiciel précis, Netty (11 sites) et Ecomouest (1 site). Un quatrième est écrit pour La Boîte Immo, mais les mentions légales que ce logiciel fournit interdisent d'exploiter la base de données : ces sites restent fermés.

Personne ne lira les mentions légales de 3 719 agences. Scout y cherche les clauses courantes : robot, extraction, base de données, simple consultation. Il laisse la source inactive s'il en trouve une, ou s'il ne trouve pas de mentions légales. Ce contrôle peut en manquer.

### Grands portails

Scout n'ouvre jamais leurs pages. Il lit les alertes qu'ils envoient, et l'utilisateur lui transmet l'annonce qu'il regarde.

Les alertes de Leboncoin, SeLoger, PAP et Bien'ici sont attendues. Celles de Logic-Immo, Figaro Immobilier, Ouest-France Immo et ParuVendu sont lues aussi, de la même façon. Tout autre expéditeur est ignoré.

| Source | Constat | Voie |
|---|---|---|
| Leboncoin | `robots.txt` : « It's forbidden to use search robots or other automatic methods » | Alerte e-mail, [documentée par le site](https://assistance.leboncoin.info/hc/fr/articles/360000969319-Comment-programmer-des-alertes-et-notifications-de-nouvelles-annonces-publi%C3%A9es), et extension |
| SeLoger, Logic-Immo | Recherche et API internes interdites aux robots. Même groupe que dans l'affaire Jinka | Alerte e-mail, [présentée par le site](https://edito.seloger.com/node/23683), et extension |
| Bien'ici | Recherches filtrées interdites aux robots | Alerte e-mail, citée dans son [aide](https://www.bienici.com/besoin-d-aide), et extension |
| PAP | Agrégateurs exclus, requêtes refusées (403). Aucune agence ne peut y publier : Scout dit donc « particulier » de toutes ses annonces | Alerte e-mail, proposée sur ses [pages d'annonces](https://www.pap.fr/annonce/vente-immobiliere), et extension |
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
| ERA | 11 690 ventes. La page de ses conditions est fermée aux robots : à lire à la main |
| Barnes | Liste en plusieurs langues, doublons à écarter |
| Repimmo, Dr House Immo | Agrégateur pour l'un, listes de pages de recherche pour l'autre |
| Notaires de France | Page construite par script, aucune annonce dans le HTML |
| Stéphane Plaza, Nestenn, L'Adresse, Blot, Liberkeys | Pas de liste d'annonces à l'adresse habituelle |
| Green-Acres, A Vendre A Louer | Liste d'annonces non trouvée ou pages non testées |

### Fermées

3G Immo publie la liste de ses 6 556 annonces et des données complètes, sous une [clause générale](https://3gimmo.com/mentions-legales). Mais ni l'adresse d'une fiche ni aucune page ouverte aux robots ne dit où est un bien : il faudrait ouvrir toutes les fiches du pays pour trouver celles d'une ville.

Efficity ferme son `robots.txt` aux robots qui ne figurent pas dans sa liste. Capifrance, Optimhome, EtreProprio, Résidences-immobilier, Maisons et Appartements et Nexity refusent les requêtes (403).

Où se trouve la liste de chaque site, à quoi ressemble l'adresse d'une fiche, et ce qui surprend dans ses pages : [repères techniques](reperes.md).

## Données publiques

Toutes gratuites et sans clé.

| Donnée | Service | Réponse au test |
|---|---|---|
| Communes, codes postaux | `geo.api.gouv.fr`, dans un fichier livré avec Scout | Oui |
| Anciennes communes et lieux-dits | Base des codes postaux de La Poste, dans le même fichier. Licence Ouverte 2.0 | Oui |
| Adresse vers coordonnées | Géoplateforme de l'IGN | Oui |
| Temps de trajet en voiture ou à pied | Géoplateforme de l'IGN, isochrones | Oui |
| Fond de carte | Géoplateforme de l'IGN, Plan IGN | Oui |
| Prix des ventes passées | DVF géolocalisé : la fiche du jeu sur `www.data.gouv.fr`, les ventes par commune sur `tabular-api.data.gouv.fr`. Licence Ouverte 2.0, deux livraisons par an | Oui |
| Risques | Géorisques : le rapport d'un point ou d'une commune. Se dit fermé par moments, quelques secondes ou plusieurs jours : Scout insiste un peu, puis attend | Oui |
| Diagnostics énergétiques | ADEME | Oui |
| Agences immobilières | OpenStreetMap, dans un annuaire livré avec Scout. Licence ODbL, © les contributeurs d'OpenStreetMap | Oui |

Scout les interroge comme un site d'annonces : sous son nom, trois secondes entre deux requêtes, arrêt au premier refus. Ce que chacun reçoit : [sécurité et vie privée](architecture.md#sécurité-et-vie-privée).

DVF ne couvre ni l'Alsace-Moselle ni Mayotte. Des ventes, Scout ne garde que le prix et la surface : ni l'adresse, ni la parcelle. Croiser le DPE d'une annonce avec la base de l'ADEME permettrait parfois de retrouver l'adresse exacte d'un vendeur. Scout ne le fait pas.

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

Trois cas, trois modèles :

- **Le site publie un plan de site, et l'adresse d'une fiche dit la ville.** C'est le cas de la plupart. Il suffit de dire où sont ses fichiers, comment lire une adresse et comment lire une page. Modèle : `scout/search/sources/safti.py`.
- **L'adresse ne dit pas la ville.** La source dit quelles recherches faire sur le site et comment lire leurs résultats (`TownSource`, dans `city_page.py`). Modèles : `century21.py` et `cimm.py`.
- **Le site d'une agence locale.** Rien à écrire s'il se lit déjà. Sinon, un lecteur pour tous les sites faits avec le même logiciel (`Reader`, dans `scout/search/local/base.py`). Modèle : `netty.py`.

Une page qui n'est pas celle d'un bien à vendre lève `SoldError` (vendu) ou `NoHomeError` (location, garage, local, programme neuf) : l'annonce n'est alors pas montrée. Une page que Scout ne comprend plus lève `SiteChangedError`.

Ajouter ensuite la source à `SOURCES`, dans `scout/search/sources/__init__.py`, ou le lecteur à `READERS`, dans `scout/search/local/__init__.py`, avant le dernier.
