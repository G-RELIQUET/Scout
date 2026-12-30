# Repères techniques, site par site

Pour qui répare un lecteur ou en ajoute un. Ce que Scout a le droit de lire, et comment il se tient, est dans [sources](sources.md).

Relevés du 23 au 26 décembre 2026. Un site change sans prévenir : si un repère est faux, corrigez-le avec le code.

## Où se trouvent les annonces

Certains fichiers mêlent fiches, pages de ville et locations : ne garder que les adresses de cette forme.

| Source | Liste des annonces | Adresse d'une fiche |
|---|---|---|
| Safti | Un fichier par type : `/sitemaps/sitemap.annonce.{type}.disponible.xml`, pour maison, appartement, terrain et immeuble. Ignorer les fichiers `vendu` | `/annonces/achat/{type}/{ville}-{cp}/{id}` |
| IAD | Un fichier par type : `/sitemap/fr/ads/{type}.xml`, pour `house`, `apartment`, `land` et `building` | `/annonce/{type}-vente-{n}-pieces-{ville}-{m2}m2/r{id}`. Les pièces et la surface manquent parfois |
| Orpi | `/sitemap-biens-a-vendre.xml` | `/annonce-vente-{type}-t{n}-{ville}-{cp}-{uuid}/`. Les pièces et le code postal manquent parfois |
| Foncia | `fr.foncia.com/achat-annonce.xml` | `/achat/{ville}-{cp ou département}/{type}/{id}.htm` |
| Citya | `/sitemap.vente.xml` | `/annonces/vente/{type}/{ville}-{cp ou code Insee}/{ref}` |
| Century 21 | `/sitemap-vente_detail.xml` pour les numéros, puis une recherche par commune et par type : `/annonces/achat-{type}/v-{ville}/` ou `/cpv-{cp}_{ville}/` | `/trouver_logement/detail/{id}/` |
| Immonot | `/sitemap.xml`, puis les fichiers de `/sitemap/annonce_detail_ancien/` | `/immobilier-notaire/detail/{réf}/achat-{type}-a-vendre-{cp}-{ville}-{departement}.html`, et deux formes proches pour les viagers et les ventes interactives |
| Espaces Atypiques | `/sitemap_index.xml`, puis `/vente-sitemap.xml` et suivants | `/ventes/{cp}-{ville}-{titre}-{id}/` |
| Propriétés-privées | La carte de `/achat/nantes`, qui porte les biens de tout le pays, puis `/sitemap.xml` | `/annonces/{réf}` |
| Expertimo | `/sitemap.xml?part=annonces-achat` | `/achat-immobilier/annonce/{id}-{type}-{n}-pieces-{ville}` |
| Mégagence | `/sitemap.xml` | `/annonces/achat/{type}/{ville}-{cp}/{id}` |
| Arthurimmo | `/sitemap.xml` | `/annonces/achat/{type}/{ville}-{cp}/{id}.htm`, ou `/annonces/viager/…` |
| Cimm | `/sitemap.xml` pour les numéros, puis une recherche autour d'une ville : `/search/achat/{type}/{ville}-{cp}` | `/bien/{titre}-p{id}` |
| Le Tuc | `/sitemap.xml` | `/vente/{departement}/{n}-{ville}/{type}/t{n}/{id}-{titre}/` |
| Noovimo | `/sitemap.xml` | `/biens-a-vendre/{id}-{type}-{n}-pieces-{ville}` |
| KW France | `/sitemap.xml` | `/vente/{type}-{n}-pieces-{ville}-{cp},{réf}`. Pour un terrain ou un immeuble, `{m2}-m2` à la place des pièces |
| Giboire | `/sitemap_index.xml`, puis `/estate-sitemap.xml` et suivants | `/achat/{type}/{ville}/{type}-t{n}-{ville}-{id}/`, ou `/terrain/terrain/{ville}/…` |

## Ce qui surprend

### Partout

Mesuré sur 5 672 vraies fiches de trois zones, le 26 décembre 2026.

- **Un prix peut n'être qu'une première offre.** Une fiche sur deux cents annonce une vente aux enchères en ligne : « prix de première offre », « prix de présentation minimum », « est proposé en vente interactive ». Chez Foncia, Noovimo, IAD et Expertimo, seul le texte le dit. Scout retient « enchères » et n'affiche pas ce montant. Il fait de même pour le premier versement d'un viager.
- **Les types de vente s'additionnent.** Un site coche « loué », et seul le texte dit que le bien part aux enchères : Scout garde les deux.
- **Autant de chambres que de pièces**, dans une fiche sur cent. Les chambres sont justes et les pièces fausses. « 1 pièce, 1 chambre » est un studio jusqu'à 30 m², et un deux-pièces de 40 à 80 m². Entre les deux, Scout ne retient ni l'un ni l'autre, sauf si Claude lit « studio » dans le texte.
- **Un jardin aussi grand que le terrain est le terrain.** La maison en occupe une part. Scout garde la surface que le texte donne pour le jardin seul.
- **« VENDU » en capitales, suivi d'un tiret, du nom de l'agence ou de celui de la commune**, au début du titre ou du texte : le bien est vendu, même si le site l'annonce disponible. En petites lettres, il faut le tiret, puis l'un de ces noms ou le bien lui-même (« Vendu - maison de ville »). « VENDU CLÉS EN MAIN », « VENDU LOUÉ » et « VENDU - loyer de 700 € » restent à vendre.
- **Une position peut être décalée exprès**, et changer à chaque visite : voir KW France.

### Safti

- Quelques locations se glissent dans les fichiers de vente.
- Les données structurées coupent la description après 300 caractères, ne comptent pas les salles d'eau et, pour un terrain, donnent sa surface comme « habitable ».
- L'exposition et les mentions « vendu » et « sous compromis » ne sont que dans la fiche donnée aux scripts de la page (`"annonce":`). La position donnée est celle de la commune : Scout la laisse de côté.
- Une annonce retirée mène à `/bien-indisponible`, une adresse que son `robots.txt` ferme. Scout ne la demande pas. Une seule fois ne prouve rien : le 23 décembre 2026, deux biens encore en vente y menaient.
- Seule la description dit si une maison est individuelle ou mitoyenne.

### IAD

- L'adresse donne la ville sans code postal : « saint-denis » peut désigner plusieurs communes. Toutes sont gardées jusqu'à l'ouverture de la fiche.
- La date du fichier est la même pour toutes les annonces.
- La fiche complète est dans `__NUXT_DATA__`, une liste où chaque valeur est désignée par son rang. Sans elle, Scout lit l'essentiel dans les données structurées.
- Une annonce sous compromis reste en ligne. Le champ `isContractSigned` le dit, sauf quand le conseiller ne l'écrit que dans son texte.
- La position est parfois celle d'une autre région : elle n'est gardée qu'à moins de 30 km de la commune.
- Pour un immeuble, la surface donnée est la surface brute. Une caractéristique signale parfois une maison mitoyenne (`joint-ownership-side`).
- Une photo ne s'affiche que si son adresse donne une taille (`?format=auto&width=1170`).
- « Garage » sans nombre dit qu'il y en a, pas combien.
- Une fiche sur vingt environ nomme deux communes, l'une dans son adresse, l'autre dans ses données. Scout suit les données.

### Orpi

- Les données sont dans l'attribut `data-estate` d'un élément de la page. Elles contiennent les coordonnées des agents, que Scout ne garde pas.
- L'heure du fichier change à chaque requête.
- Une case à « faux » peut n'avoir jamais été remplie : seul « vrai » compte.
- Les stationnements et les programmes neufs sont laissés de côté, car chaque logement d'un programme a déjà sa propre annonce.
- `subType` dit si une maison est individuelle (`detached`) ou mitoyenne (`terraced`, `end_of_terrace`, `semi_detached`). Une maison de ville (`townhouse`) peut être l'un ou l'autre : Scout ne tranche pas.
- Les charges de copropriété (`condoCharge`) sont celles d'une année : la page l'écrit quand elle les affiche.
- L'état est un code. `new` dit que le bien a été refait, pas qu'il est neuf ; `fair` veut dire « à rafraîchir » et `poor` « gros travaux ».
- Un bien vendu reste souvent en ligne, et aucun champ ne le dit : c'est la description qui commence par « VENDU » ou « Sous compromis ». Un quart des fiches relevées étaient dans ce cas. Une mention écrite seulement sur une photo échappe à Scout.

### Foncia

- Les données sont dans l'élément `serverApp-state`. Seule une caractéristique marquée « disponible » compte : le site écrit « Non » pour le jardin de maisons dont la description en vante un.
- Une adresse sur cinq donne le département au lieu du code postal.
- `disponibilite` à « faux » s'affiche « Vendu loué ». `mitoyennete` ne compte qu'à « vrai ».
- Une page « Bien indisponible » peut venir d'une panne : elle ne suffit pas à dire l'annonce retirée.
- Le site refuse que ses photos s'affichent ailleurs que sur ses pages : Scout ne garde que leur nombre.

### Citya

- 5 442 des 14 166 adresses du fichier mènent à une page de ville.
- Le nombre placé après la ville est un code postal ou, une fois sur quatre, un code Insee.
- Un immeuble ou un terrain vendu mais encore en ligne n'est pas reconnu : rien ne le dit dans les pages vues.
- Seule la description donne le nombre de chambres et dit qu'une maison est individuelle. « Mitoyenneté d'1 côté » est parfois une caractéristique, comme « Maison neuve » et « Vue dégagée ».
- « 1 niveau » ne veut pas dire « de plain-pied » : sur 23 maisons qui le portent, 15 ont un étage.

### Century 21

- L'adresse d'une fiche n'est qu'un numéro : Scout suit la liste entière et fait une recherche par commune et par type.
- Un nom seul (`v-`) ne marche que s'il est unique en France, sinon il faut le code postal (`cpv-`). Les anciens noms (« Ancenis », « La Baule », « Olonne-sur-Mer ») gardent leurs propres résultats.
- Aucune donnée structurée : tout est lu dans le texte affiché, et les classes énergie et climat dans un dessin, où la flèche du bien a un bord sombre.

### Immonot

- Des notaires de toute la France, sur un même site. Les données structurées disent la ville, le prix et le texte ; les caractéristiques ne sont qu'à l'écran.
- « Rez-de-chaussée » est écrit d'office : ce n'est pas une information.
- « Chauffage collectif » est une case de la rubrique « Les + », à part du type de chauffage. Un balcon n'a parfois que sa surface.
- Le prix d'un viager ou d'une vente interactive n'est pas gardé : ce n'est pas celui du bien.
- Le département suit la ville dans l'adresse : il s'en retire.
- « 2 places de parking » et « 2 garages » sont les deux mêmes : le site écrit le nombre deux fois.

### Espaces Atypiques

- La liste garde les biens vendus, parfois depuis des années : seule la fiche dit lesquels sont encore à vendre. La moitié des fiches ouvertes sont dans ce cas, et Scout ne les rouvre pas.
- Les titres, écrits par une personne, ne disent pas sûrement le type du bien.
- L'étiquette « Vente interactive » (`400-vente-interactive`) désigne une vente aux enchères en ligne : le « Prix de départ » affiché n'est pas enregistré. Vérifié sur une seule fiche, celle d'un bien déjà vendu.

### Propriétés-privées

- L'adresse ne dit que la référence. Le type, la commune, le prix, la surface et les pièces viennent de la carte de `/achat/nantes`, une page de 8 Mo qui porte les biens de tout le pays.
- Il en manque un sur dix. Le plan de site, qui mêle ventes et locations, sert seulement à ne pas dire retiré un bien qui quitte la carte.
- Un bien vendu y reste un moment : seule sa fiche le dit.
- La position donnée est celle de la commune : Scout la laisse de côté.

### Expertimo

- Un bien sous compromis reste dans la liste (5 des 13 fiches enregistrées), et ses données structurées le disent encore disponible. Seuls le `statut` donné aux scripts de la page et la phrase « Ce bien est sous compromis de vente » le révèlent.
- Les données structurées coupent la description après 500 caractères et donnent dix photos au plus.
- Une case à « NON » n'est pas une réponse : elle se trouve aussi sous un texte qui vante la piscine. Seul « OUI » compte.
- Des milliers d'annonces anciennes sont datées du 3 décembre 2025 ou du 14 octobre 2026, jours où le site les a reprises d'un coup : Scout ignore ces deux dates.

### Mégagence

- Aucune donnée structurée : tout est lu dans ce que la page affiche.
- « Jardin » est coché dès qu'il y a un terrain, « Balcon / Terrasse » ne dit pas lequel, « Salles de bain » oublie parfois les salles d'eau, et la carte montre le centre de la commune : Scout laisse ces indications de côté.
- « 1 niveau » ne veut pas dire « de plain-pied » : la moitié des maisons qui le portent ont un étage.
- Un bien vendu ou sous compromis reste dans la liste, près d'une fois sur deux. Un bandeau sur les photos le dit.
- Le plan de site donne des adresses sans « www », que le site redirige.
- Son `robots.txt` réserve ses textes (`use=reference`) : Scout n'en montre que le début, et ne les donne pas à Claude.

### Arthurimmo

- Une seule liste, sans rien qui dise si elle a changé : elle est reprise en entier à chaque passage (1,9 Mo).
- La page ne porte aucune donnée sur le bien. Tout est lu dans deux listes de libellés, où l'agence laisse beaucoup de cases vides, et la classe climat n'existe que dans un dessin.
- Une fiche pèse 2,4 Mo, presque tout en feuille de style.
- « Mise à jour le » bouge seule : ce n'est pas une date de publication.

### Cimm

- L'adresse d'une fiche ne contient qu'un numéro et un titre écrit à la main.
- La recherche d'une ville montre ce qui est à moins de 15 km au nord, au sud, à l'est et à l'ouest de son centre : Scout interroge donc une ville tous les 8 km environ.
- Une ville que le site ne connaît pas affiche tout le pays.
- La liste compte aussi environ 270 biens qui ne sont pas à vendre, surtout des locations.

### Le Tuc

- Pages faites avec le logiciel La Boîte Immo, sans données structurées : chaque ligne du tableau porte un nom dans son code (`table-aria__tr--surf`), et les faits se lisent là.
- Un bien vendu reste en ligne, et seul le bandeau de la fiche fait foi : environ 180 titres disent « vendu », parfois pour un bien encore à vendre (« vendu loué »).
- Les classes énergie sont des images que `robots.txt` ferme : seules F et G sont écrites.

### Noovimo

- Le nombre de pièces est toujours vide dans les données structurées : Scout le lit dans la phrase que le site y fabrique. Un « 0 » ailleurs veut dire « non rempli ».
- Le site coupe les titres à 60 caractères, souvent au milieu d'un mot.
- Ses agents comptent les niveaux avec ou sans le rez-de-chaussée.

### KW France

- L'adresse de la liste mène à la même sous `/fr/`, que Scout garde.
- Une adresse sur vingt-cinq ne porte que la référence : l'annonce est comptée, mais jamais ouverte, faute de ville.
- La fiche complète est dans `_TEMPLATE_DATA`, du JSON en base64, avec une dizaine de biens ressemblants et les coordonnées des agents, que Scout ne lit pas.
- Pour un terrain ou un immeuble, les données structurées ne donnent que le prix.
- La position est souvent décalée exprès (`approx`), d'un rayon écrit en kilomètres (`radius`), et tirée au sort à chaque visite. Pour un rayon d'un kilomètre, l'écart est de 1,4 km une fois sur deux, et va jusqu'à 3,4 km. Scout l'arrondit et garde la première : sinon, un bien au bord de la zone cherchée apparaîtrait un jour et disparaîtrait le lendemain. Pour un rayon plus grand, il ne garde rien.
- L'état et le chauffage sont des numéros que la page n'explique jamais. Les sites d'agences faits avec le même logiciel, Netty, les expliquent.

### Giboire

- Ses fichiers mêlent ventes, locations, bureaux et programmes neufs, coupés tous les mille biens : l'un d'eux peut ne contenir aucun bien à vendre.
- Toutes les annonces sont mises à jour chaque soir : aucune date ne dit quand un bien a été mis en vente.
- La fiche est dans l'`ItemList` des données structurées, car le premier `RealEstateListing` décrit la page elle-même.
- « T1 » désigne aussi une maison à démolir.
- Un bien sans prix n'a presque rien dans ses données structurées : Scout lit alors ce que la page affiche.

## Sites d'agences locales

Quatre lecteurs, essayés dans cet ordre (`scout/search/local/`).

- **Netty.** La fiche complète est dans `_TEMPLATE_DATA`, comme chez KW France, et la page y explique ses numéros. Un bien vendu reste dans le plan de site : seule sa fiche le dit (`promo`). La position est décalée comme chez KW France. Le prix d'un viager est son bouquet, et le jardin d'un appartement, dès le premier étage, celui de la résidence. L'étage 0 n'est un rez-de-chaussée que si le nombre d'étages est rempli : sinon, personne n'a rien écrit. La page affiche « € /mois » après toutes les charges, même celles d'un trimestre ou d'une année : Scout ne les garde pas.
- **La Boîte Immo.** Se reconnaît à `<meta property="generator" content="bObcat">` ; des photos chez `staticlbi.com` ne prouvent rien. Une dizaine d'habillages, quatre formes d'adresses : ce lecteur ne connaît que l'habillage du Tuc, et laisse les autres au dernier lecteur.
- **E-comouest.** Des agences de l'Ouest, reconnues à la signature en bas de page. `/r7-i1-maisons-a-vendre.html` est une liste, `/b587-u7-maison-clisson.html` une fiche, et un bien a une adresse par rubrique où il figure. Le plan de site est laissé de côté : personne ne le tient à jour, et l'un d'eux contenait des milliers de pages écrites par un pirate.
- **Les autres.** Personne ne les a décrits à Scout. Il cherche les adresses faites sur le même modèle, dans le plan de site puis dans la liste que montre le site, et en ouvre dix au plus pour s'assurer que ce sont des biens à vendre. Un plan n'est pas toujours tenu à jour : Scout lui préfère la liste affichée dès qu'il y manque un bien qu'elle montre. Biens vendus, lots neufs, garages et locations partagent souvent la même forme d'adresse : seule la page tranche. Trois sites sur quatre publient un plan qui porte leurs annonces ; les autres se lisent par leur liste.

Une liste mal lue coûte cher : ce que Scout n'y voit plus passe pour retiré.

- **Une liste qui se dit plus longue que ce qu'elle montre** (« 1 à 12 sur 105 biens », « page 1 sur 9 ») sans mener à la suite n'est pas suivie.
- **Des pages suivantes dessinées par un programme** (`twbsPagination`) laissent quand même leur adresse dans le code de la page : Scout la lit là, sans lancer le programme.
- **Une liste par type de bien** (« vente-appartement », « vente-maison ») : Scout suit aussi celles qui portent le même nom au type près.
- Limite connue : quand le seul lien « Ventes » d'un site mène à ses maisons, ses appartements restent invisibles (un site sur les 62 lus).

Ce que ces pages ont de trompeur :

- Une « Surface » sans autre précision est parfois celle du terrain. Scout ne la prend pour la surface habitable que si rien de plus sûr ne la donne.
- La surface d'une cuisine ou d'un grenier peut se trouver à la place où l'on attend celle du logement. Scout refuse donc une surface qui laisserait moins de 7 m² par pièce : sur 4 142 vrais biens, aucun n'est sous 8,1.
- « Chambre 1 » est la première chambre, pas un nombre de chambres.
- « Type » tout court est parfois celui du stationnement, du terrain ou du chauffage. Scout ne le croit que s'il nomme une maison ou un appartement ; sinon, « Type de bien » et le titre passent avant.
- « En découvrir plus sur ce bien » n'annonce pas d'autres biens, comme « En découvrir plus » seul : la fiche continue dessous.
- Un lien `href="javascript:…"` est un bouton : ce qu'il dit ne mène nulle part.
- La classe énergie ou climat est parfois loin de son nom, collée à sa mesure (« C 151 kWh/m²/an »), ou seulement dans un `data-…`, un style ou le nom d'une image. « Consommation gaz » est la classe climat. La classe climat n'est jamais lue dans un `id` : le seul logiciel qui l'y écrit met « a » partout.
- Le premier montant d'une page sans prix est souvent celui de l'énergie : « entre 1 200 € et 1 700 € par an ». Ce qui se paie à l'année n'est ni un prix ni un loyer. Un bien sans prix lisible est gardé, sans prix.
- « Mise à prix », « première offre possible », ou « prix de départ » avec une vente interactive : c'est une vente aux enchères, et son prix n'est pas enregistré.
- « SDB/SDE : 2 » est un total : il ne s'ajoute pas aux salles de bain et aux salles d'eau comptées à part.
- « Garage : oui » et « Garage : 16 m² » disent qu'il y a au moins une place, sans dire combien (`parking`).
- L'état du bien vient d'un champ « État », et seulement de mots sûrs : « Bon », « À rénover ». Quand deux champs se contredisent, Scout ne dit rien.
- Une liste sous « Autres », « Équipements » ou « Prestations » coche ce que Scout reconnaît. « Commodités » parle le plus souvent du quartier.
- Les photos sont celles du dossier de l'image principale ou d'une photo que la page agrandit, sinon du dossier qui a le plus de vraies photos. Quand chaque photo a son propre dossier, Scout prend la rangée entière. Une photo donnée en deux tailles (`-1600x900`, `?w=900`) n'est montrée qu'une fois. Une image qui mène à l'accueil est un logo. Les bannières, les portraits et les images « pas de photo » sont laissés de côté.
- La ligne juste au-dessus du titre est parfois la commune : elle l'emporte sur l'adresse de l'agence. Une ligne seule comme « REZÉ (44400) » aussi, mais elle peut dire où est l'agence : elle cède à la commune que le titre nomme et que l'adresse de la page confirme. « À 8 km de Nantes » ne dit pas la ville : elle reste non précisée.
- Sur une page sans prix, « dépôt de garantie » ou « à la charge du locataire » annonce une location, sauf si le bien est vendu loué, ou si la ligne vient d'un barème d'honoraires : « % », « €/m² », « compromis » ou « réservation » sur cette ligne ou l'une de ses voisines.
- Les charges annuelles de copropriété, dites dans la phrase que la loi impose, sont le seul chiffre qu'une règle prend dans une description.
- Certaines listes ont une ligne par pièce (« 1 Salle de bains », deux fois) : Scout compte les lignes.
- « 13 chambres » dans 56 m² est une faute de frappe : le nombre de chambres reste non précisé.
- `yearBuilt` dit la même année que la page, partout où elle l'écrit. `additionalProperty` décale parfois noms et valeurs (« Année de construction : sud ») : chaque valeur est contrôlée.
- Certains logiciels mettent tous leurs bandeaux (« Vendu », « Sous offre ») dans chaque page et cachent ceux qui ne servent pas : Scout n'y voit pas un bien vendu.

Les conditions sont lues par des règles, dans `scout/search/local/admission.py`. Une phrase qui parle de robots, d'extraction, d'une base de données ou de simple consultation ferme le site, sauf si elle dit seulement ce que l'agence fait elle-même de ses données. Un refus est une page de moins de 200 mots dont le titre le dit, ou de moins de 100 mots autour d'un captcha ou d'un mot de passe : une vraie page porte parfois l'un ou l'autre.

L'annuaire `scout/search/local/agencies.csv` vient d'OpenStreetMap, où 9 508 bureaux d'agences indiquaient un site le 25 décembre 2026. Sans les réseaux, les portails, les bailleurs, les constructeurs et les sites présents dans quatre départements ou plus, il en reste 3 719. Pour le refaire : `python tools/update_agencies.py`.
