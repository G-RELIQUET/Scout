# Critères de recherche

Liste validée le 23 décembre 2026. Tous les critères sont facultatifs, sauf le type de bien, la localisation et le prix maximum.

## Trois niveaux d'exigence

| Niveau | Effet |
|---|---|
| **Obligatoire** | Écarte l'annonce qui ne le respecte pas |
| **Souhaité** | Fait monter l'annonce dans la liste, n'écarte jamais |
| **Indifférent** | Ignoré. C'est la valeur de départ |

Un jardin peut ainsi être obligatoire pour l'un et simplement apprécié par l'autre.

Parmi les annonces du même jour, celles qui remplissent tous les critères obligatoires viennent avant celles qui sont « à vérifier ». Puis la mieux notée vient en premier.

## Décrire sa recherche avec ses mots

Pour une nouvelle recherche, vous pouvez écrire ce que vous cherchez : « Maison avec 3 chambres à moins de 20 km d'Angers, 300 000 € maximum. Si possible un jardin d'au moins 300 m², au calme. » Claude remplit le formulaire à votre place.

- Ce que vous demandez devient obligatoire. Ce que vous espérez (« si possible », « idéalement ») devient souhaité.
- Le type de bien et le prix sont toujours obligatoires. Si vous les espériez seulement, Scout vous le signale, pour que vous élargissiez votre choix.
- Ce qu'aucun critère ne dit, comme « au calme », devient un souhait libre.
- Ce qui n'entre pas dans le formulaire, comme « à 30 minutes en train », est affiché avec la raison. Rien n'est laissé de côté en silence.
- Un critère dont vous ne parlez pas reste indifférent. Claude ne devine rien.

Rien n'est enregistré avant votre accord : relisez le formulaire, corrigez-le, puis enregistrez-le.

## La note

Chaque annonce affiche un pourcentage, sa note : la part de votre recherche qu'elle remplit. Chaque critère et chaque souhait libre compte autant, en entier s'il est rempli, à moitié s'il reste à vérifier, pour rien sinon. Ce n'est pas un avis sur le bien.

Scout la calcule lui-même. Claude ne note pas : il dit si l'annonce répond à vos souhaits libres, mots de l'annonce à l'appui, et résume le bien en une phrase.

Une annonce écartée n'a pas de note. Celle dont Scout n'a pas lu la page non plus : son adresse ne dit presque rien.

## Quand l'annonce ne dit rien

Beaucoup d'annonces oublient l'étage, l'exposition ou le balcon. Si un critère obligatoire n'est pas renseigné, Scout garde l'annonce avec l'étiquette « à vérifier ». Un réglage « strict », critère par critère, permet d'écarter aussi ces annonces.

Une réponse partielle laisse aussi la question ouverte. « Chauffage collectif » ne dit pas quelle énergie : l'annonce est « à vérifier ».

Le réglage « strict » attend que Scout ait tout lu : la fiche, puis la description quand le critère en dépend. Avant cela, une information absente est seulement « pas encore lue », et l'annonce reste « à vérifier ». Une annonce dont Scout n'a pas pu ouvrir la fiche reste dans ce cas.

Quand aucun champ ne répond mais que la description en parle, Scout montre la phrase : « Stationnement à vérifier, le texte dit : … ». Il ne conclut pas tout seul, car « garage » peut être là pour dire qu'il n'y en a pas. Claude lit ensuite la description et tranche, si elle le permet.

Scout vérifie chaque réponse de Claude avec des mots français. Une annonce écrite dans une autre langue reste donc « à vérifier » pour presque tout.

## Liste

Origine de l'information : **champ** (donnée structurée de l'annonce), **texte** (description lue par Claude), **calcul**, **public** (données ouvertes de l'État).

### Projet

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Transaction | Achat ou location | Champ | 1.0 pour l'achat |
| Type de bien | Maison, appartement, terrain, immeuble | Champ | 1.0 |
| Maison individuelle | Oui, sans mur mitoyen | Champ, texte | 1.0 |
| Ancien ou neuf | Ancien, programme neuf, les deux | Champ, texte | 1.0 |
| État et travaux | Refait, bon état, à rafraîchir, gros travaux | Champ, texte | 1.0 |
| Ventes à exclure | Viager, nue-propriété, enchères, bien loué, résidence gérée | Champ, texte | 1.0 |

Une maison « semi-individuelle » partage un mur avec sa voisine : elle ne compte pas comme individuelle. Quand aucun champ ne le dit, Scout reconnaît ces expressions dans la description, sans Claude.

Un bien construit il y a plus de cinq ans est ancien, même si l'annonce ne le dit pas.

Une vente ordinaire va sans dire. Si la description ne contient aucun mot de ce que vous excluez, l'annonce convient. Si elle en contient un, l'annonce est « à vérifier », avec la phrase. Claude la lit ensuite. S'il confirme, mots de l'annonce à l'appui, elle est écartée. Si ces mots ne suffisent pas, elle reste « à vérifier ».

### Localisation

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Villes | Une ou plusieurs communes | Champ | 1.0 |
| Rayon | Kilomètres autour d'une commune ou d'une adresse | Calcul | 1.0 |
| Communes exclues | Liste | Champ | 1.0 |
| Zone dessinée sur la carte | Tracé libre | Calcul | Plus tard |
| Proximité | Gare, école, commerces à moins de x km | Public | Plus tard |

Villes et rayon s'ajoutent : une annonce convient si elle est dans une des villes **ou** dans le cercle. Une commune exclue sort des deux. Un trajet obligatoire réduit ensuite cette zone, ou suffit à la dire.

Une annonce donne rarement l'adresse exacte. Distances et trajets partent donc de la position approximative, ou du centre de la commune, et l'écran le signale. Une position à plus de 8 km de la commune annoncée est ignorée : certains sites placent un bien en mer, ou à l'adresse de l'agence.

La commune de l'adresse choisie compte toujours, même quand son centre est hors du cercle. Un bien dont on ne connaît que cette commune est alors « à vérifier » : il peut être à deux rues, ou à l'autre bout de la ville.

### Trajets

Jusqu'à cinq adresses qui comptent pour vous, par exemple le travail et la famille. Chacune a le nom que vous lui donnez.

| Réglage | Choix |
|---|---|
| Lieu | Une commune ou une adresse |
| Moyen | En voiture ou à pied |
| Durée à ne pas dépasser | De 5 minutes à 3 heures, ou aucune |
| Exigence | Obligatoire, souhaité, ou seulement montré |

Chaque bien montre alors, côte à côte, le temps qu'il faut pour aller à chacune. Avec plusieurs trajets obligatoires, Scout cherche là où ils sont tous respectés. Il regarde aussi un peu au-delà de la limite, car un bien peut être plus près que le centre de sa commune.

L'IGN dessine une fois, pour chaque adresse, d'où l'on y arrive en 5, 10 ou 15 minutes, jusqu'à 3 heures. Scout compare ensuite les biens à ces dessins, sur votre ordinateur. Les durées vont donc de cinq en cinq minutes, et ne comptent ni les bouchons ni les transports en commun. Quand une annonce ne donne que sa commune, ou une position floue, Scout ajoute une marge, cinq minutes en voiture et trente à pied, et dit « à vérifier » plutôt que de trancher à tort.

Pour ce calcul, l'IGN reçoit l'adresse, sans son nom ni le vôtre, et rien sur les biens. Le fond des cartes vient aussi de lui : quand une carte s'affiche, il en voit la zone.

### Budget

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Prix | Minimum, maximum, honoraires inclus | Champ | 1.0 |
| Marge de négociation | Montrer aussi les biens jusqu'à x % au-dessus | Calcul | 1.0 |
| Prix au m² | Maximum | Calcul | 1.0 |
| Baisse de prix | Signaler toute baisse | Calcul | 1.0 |
| Charges de copropriété | Maximum par an | Champ, texte | 1.0 |
| Taxe foncière | Maximum par an | Texte | Plus tard |
| Budget complet | Prix, frais de notaire et travaux | Calcul | Plus tard |

« Baisse de prix » en obligatoire : Scout suit aussi les annonces à qui il ne manque que cela, et les montre dès que leur prix baisse.

Sans rien régler, la page « Baisses » montre [celles des biens qui vous intéressent](architecture.md#les-baisses-de-prix) : à trier, gardés, ou écartés parce que trop chers.

### Surfaces et pièces

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Surface habitable | Minimum, maximum | Champ, texte | 1.0 |
| Surface du terrain | Minimum, maximum | Champ, texte | 1.0 |
| Pièces | Minimum, maximum | Champ, texte | 1.0 |
| Chambres | Minimum, maximum | Champ, texte | 1.0 |
| Salles de bain ou d'eau | Minimum | Champ, texte | 1.0 |
| Plain-pied, ou chambre au rez-de-chaussée | Oui | Texte | 1.0 |
| Surface du séjour | Minimum | Texte | Plus tard |

Des agents donnent la surface au sol à la place de la surface habitable. Quand le texte donne les deux, « 187 m² au sol (121 m² habitables) », Scout retient la seconde.

### Extérieur

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Jardin | Oui, avec surface minimum | Champ, texte | 1.0 |
| Balcon, terrasse, loggia | Oui | Champ, texte | 1.0 |
| Piscine | Souhaitée ou refusée | Champ, texte | 1.0 |
| Exposition | Sud, est, ouest, nord | Champ, texte | 1.0 |
| Vue | Dégagée, sans vis-à-vis | Texte | 1.0 |

Beaucoup de maisons annoncent leur terrain sans chiffrer leur jardin. Scout retire alors la surface habitable du terrain, et compare ce qui reste au jardin demandé.

### Stationnement et annexes

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Garage, parking, box | Oui, avec un nombre minimum au choix | Champ, texte | 1.0 |
| Cave, sous-sol, grenier | Oui | Champ, texte | 1.0 |
| Dépendance, atelier, combles aménageables | Oui | Texte | Plus tard |

« Garage : oui » ne dit pas combien de voitures y tiennent. Si vous demandez deux places, l'annonce est « à vérifier ».

### Appartement et copropriété

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Étage | Minimum, maximum, pas de rez-de-chaussée, dernier étage | Champ, texte | 1.0 |
| Ascenseur | Exigé à partir d'un étage donné | Champ, texte | 1.0 |
| Copropriété en procédure | À exclure | Texte | Plus tard |

### Énergie et bâti

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Classe énergie (DPE) | Classe la plus basse acceptée, de A à G | Champ, texte | 1.0 |
| Classe climat (GES) | Classe la plus basse acceptée, de A à G | Champ, texte | 1.0 |
| Chauffage | Gaz, pompe à chaleur, électrique, bois, collectif | Champ, texte | 1.0 |
| Année de construction | Minimum, maximum | Champ, texte | 1.0 |
| Assainissement | Tout-à-l'égout ou fosse | Texte | Plus tard |
| Fibre | Oui | Public | Plus tard |

### Risques et marché

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Risques | Inondation, sols argileux, pollution | Public (Géorisques) | 1.0 |
| Écart avec le marché | Comparaison avec les ventes récentes de la commune | Public (DVF) | 1.0 |
| Bruit | Route, voie ferrée, aéroport | Texte, public | Plus tard |

Un risque faible n'écarte pas un bien, et un risque connu ailleurs dans la commune non plus : il est « à vérifier ». Le détail est dans [les données publiques](architecture.md#les-données-publiques).

### Annonce

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Vendeur | Particulier ou professionnel. Sur les sites où les deux publient, il reste « non précisé » si l'annonce ne le dit pas | Champ | 1.0 |
| Mots obligatoires ou interdits | Liste libre | Texte | 1.0 |
| Avec photos seulement | Oui | Champ | 1.0 |
| Ancienneté de l'annonce | En ligne depuis x jours au plus | Calcul | 1.0 |

Un mot obligatoire est reconnu au singulier comme au pluriel. Un mot interdit n'est reconnu que tel qu'il est écrit, aux majuscules et aux accents près. Une annonce dont Scout ne trouve pas la description est « à vérifier ».

### Souhaits libres

Une liste, un souhait par ligne : « au calme », « charme de l'ancien », « pas de lotissement ». Vingt au plus. Pour chacun, Claude cherche dans l'annonce ce qui y répond et cite le passage. Un souhait n'écarte jamais une annonce.

## Exemple de recherche

Recherche fictive, pour montrer comment les niveaux se combinent.

| Critère | Réglage | Niveau |
|---|---|---|
| Type de bien | Maison | Obligatoire |
| Localisation | 20 km autour de Nantes | Obligatoire |
| Prix | 350 000 € maximum, marge de 5 % | Obligatoire |
| Chambres | 3 minimum | Obligatoire |
| Jardin | 300 m² minimum | Obligatoire |
| Classe énergie (DPE) | D ou mieux | Souhaité |
| Garage, parking, box | Oui | Souhaité |
| Exposition | Sud | Souhaité |
| Souhaits libres | « au calme », « pas de lotissement » | Souhaité |
