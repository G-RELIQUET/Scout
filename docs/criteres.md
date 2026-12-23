# Critères de recherche

Liste validée le 23 décembre 2026. Tous les critères sont facultatifs, sauf le type de bien, la localisation et le prix maximum.

## Trois niveaux d'exigence

| Niveau | Effet |
|---|---|
| **Obligatoire** | Écarte l'annonce qui ne le respecte pas |
| **Souhaité** | Fait monter la note, n'écarte jamais |
| **Indifférent** | Ignoré. C'est la valeur de départ |

Un jardin peut ainsi être obligatoire pour l'un et simplement apprécié par l'autre.

## Quand l'annonce ne dit rien

Beaucoup d'annonces oublient l'étage, l'exposition ou le balcon. Si un critère obligatoire n'est pas renseigné, Scout garde l'annonce avec l'étiquette « à vérifier ». Un réglage « strict », critère par critère, permet d'écarter aussi ces annonces.

## Liste

Origine de l'information : **champ** (donnée structurée de l'annonce), **texte** (description lue par Claude), **calcul**, **public** (données ouvertes de l'État).

### Projet

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Transaction | Achat ou location | Champ | 1.0 pour l'achat |
| Type de bien | Maison, appartement, terrain, immeuble | Champ | 1.0 |
| Ancien ou neuf | Ancien, programme neuf, les deux | Champ, texte | 1.0 |
| État | Refait, bon état, à rafraîchir, gros travaux | Texte | 1.0 |
| À exclure | Viager, nue-propriété, enchères, bien loué, résidence gérée | Texte | 1.0 |

### Localisation

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Villes | Une ou plusieurs communes | Champ | 1.0 |
| Rayon | Kilomètres autour d'une commune ou d'une adresse | Calcul | 1.0 |
| Communes exclues | Liste | Champ | 1.0 |
| Temps de trajet | Minutes en voiture ou à pied vers une adresse | Calcul | 1.0 |
| Zone dessinée sur la carte | Tracé libre | Calcul | Plus tard |
| Proximité | Gare, école, commerces à moins de x km | Public | Plus tard |

Une annonce donne rarement l'adresse exacte. Distances et trajets partent donc de la position approximative, ou du centre de la commune, et l'écran le signale.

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

### Surfaces et pièces

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Surface habitable | Minimum, maximum | Champ | 1.0 |
| Surface du terrain | Minimum, maximum | Champ | 1.0 |
| Pièces | Minimum, maximum | Champ | 1.0 |
| Chambres | Minimum, maximum | Champ | 1.0 |
| Salles de bain ou d'eau | Minimum | Champ, texte | 1.0 |
| Plain-pied, ou chambre au rez-de-chaussée | Oui | Texte | 1.0 |
| Surface du séjour | Minimum | Texte | Plus tard |

### Extérieur

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Jardin | Oui, avec surface minimum | Champ, texte | 1.0 |
| Balcon, terrasse, loggia | Oui | Champ, texte | 1.0 |
| Piscine | Souhaitée ou refusée | Champ, texte | 1.0 |
| Exposition | Sud, est, ouest, nord | Texte | 1.0 |
| Vue | Dégagée, sans vis-à-vis | Texte | 1.0 |

### Stationnement et annexes

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Garage, parking, box | Nombre minimum | Champ, texte | 1.0 |
| Cave, sous-sol, grenier | Oui | Texte | 1.0 |
| Dépendance, atelier, combles aménageables | Oui | Texte | Plus tard |

### Appartement et copropriété

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Étage | Minimum, maximum, pas de rez-de-chaussée, dernier étage | Champ, texte | 1.0 |
| Ascenseur | Exigé à partir d'un étage donné | Champ, texte | 1.0 |
| Copropriété en procédure | À exclure | Texte | Plus tard |

### Énergie et bâti

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| DPE | Classe la plus basse acceptée, de A à G | Champ, texte | 1.0 |
| GES | Classe la plus basse acceptée, de A à G | Champ, texte | 1.0 |
| Chauffage | Gaz, pompe à chaleur, électrique, bois, collectif | Texte | 1.0 |
| Année de construction | Minimum, maximum | Champ, texte | 1.0 |
| Assainissement | Tout-à-l'égout ou fosse | Texte | Plus tard |
| Fibre | Oui | Public | Plus tard |

### Risques et marché

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Risques | Inondation, sols argileux, pollution | Public (Géorisques) | 1.0 |
| Écart avec le marché | Comparaison avec les ventes récentes de la commune | Public (DVF) | 1.0 |
| Bruit | Route, voie ferrée, aéroport | Texte, public | Plus tard |

### Annonce

| Critère | Réglage | Origine | Version |
|---|---|---|---|
| Vendeur | Particulier ou professionnel | Champ | 1.0 |
| Mots obligatoires ou interdits | Liste libre | Texte | 1.0 |
| Avec photos seulement | Oui | Champ | 1.0 |
| Ancienneté | En ligne depuis moins de x jours | Calcul | 1.0 |

### Souhaits libres

Un champ de texte : « lumineux, au calme, charme de l'ancien, pas de lotissement ». Claude évalue chaque souhait et cite le passage qui justifie sa réponse. Prévu pour la 1.0.

## Exemple de recherche

Recherche fictive, pour montrer comment les niveaux se combinent.

| Critère | Réglage | Niveau |
|---|---|---|
| Type de bien | Maison | Obligatoire |
| Localisation | 20 km autour de Nantes | Obligatoire |
| Prix | 350 000 € maximum, marge de 5 % | Obligatoire |
| Chambres | 3 minimum | Obligatoire |
| Jardin | 300 m² minimum | Obligatoire |
| DPE | D ou mieux | Souhaité |
| Garage | 1 minimum | Souhaité |
| Exposition | Sud | Souhaité |
| Souhaits libres | « au calme, pas de lotissement » | Souhaité |

## Reste à fournir

Une recherche réelle, avec le niveau de chaque critère, pour les essais du jalon 2. Elle reste hors du dépôt.
