# Design du tableau de bord

Pour qui ajoute une page, un bouton ou une phrase. Le tableau de bord s'adresse à des personnes qui cherchent un logement, pas à des techniciens : tout doit se comprendre sans aide.

## L'idée : les photos d'abord

On choisit un logement avec les yeux. Scout laisse donc la couleur aux photos : tout le reste est blanc, noir et gris. L'inspiration vient de [Mobbin](https://mobbin.com), une galerie de captures d'écran : de grandes images, de grands titres, beaucoup d'air, et rien autour.

| Élément | Règle |
|---|---|
| Photo | Grande, à coins ronds, sans bordure ni ombre. Le texte vient dessous. Trois petits signes seulement : la part de la recherche que le bien remplit en haut à gauche (« 95 % »), le cœur en haut à droite, le nombre de photos en bas à droite. Dans une liste, deux flèches font défiler les photos sans ouvrir la fiche. Elles ne paraissent qu'au passage de la souris, et restent là sur un écran tactile. Le nombre devient alors un rang, « 3/12 », et la dernière photo ramène à la première. Le site de l'annonce n'apprend rien de plus avant le premier clic : les autres photos ne sont demandées qu'ensuite |
| Titre | Très grand, gras, serré. Un seul par page |
| Bloc gris | Réunit ce qui va ensemble, sans bordure. Ce qui se pose dessus est blanc |
| Bouton | Toujours rond. Noir pour ce que la personne est venue faire, gris pour le reste |
| Pastille sombre | Flotte en bas de la fenêtre et attend une réponse : enregistrer, dire pourquoi on écarte. Absente quand elle n'a rien à demander |

| Couleur | Rôle | Variable |
|---|---|---|
| Noir | Lire, agir, ce qui est choisi | `--ink` |
| Gris | Réunir, ou passer au second plan | `--sunken`, `--strong`, `--soft` |
| Rouge | Une panne, une erreur de saisie, une suppression. Pas un site qui refuse Scout : il n'y a rien à réparer, c'est dit en gris | `--alert` |

En sombre, le noir et le blanc s'échangent. Une page prend l'affichage de l'ordinateur, sauf si l'utilisateur a choisi : le soleil ou la lune de la barre du haut, ou « Affichage », dans « État ». `look.js` lit ce choix avant tout dessin. Une couleur s'écrit donc avec `light-dark()`, jamais avec `prefers-color-scheme` seul. Aucune autre couleur, sauf les lettres du DPE, qui gardent les leurs : elles sont officielles.

| Signe | Pour un bien | Pour l'utilisateur |
|---|---|---|
| Coche | Répond au critère | Garder |
| Croix | N'y répond pas | Écarter |
| Point d'interrogation | L'annonce n'en dit rien : à vérifier | Demander à l'agence |
| Cœur | | Coup de cœur : vide sur fond sombre, plein sur fond blanc |

Le cœur va avec n'importe quelle étape du suivi. Sur un bien encore à trier, il le garde aussi. Un bien écarté n'en a pas.

Une couleur ne porte jamais seule une information : un mot ou un signe la double toujours. Pas de dégradé, pas d'emoji, pas de décor qui n'apprend rien.

## Partir de l'existant

- `base.css` : couleurs, espacements, tailles de texte, boutons, champs, étiquettes, tableaux, messages. La liste est en tête du fichier.
- `base.js` : créer un élément, interroger l'API, écrire un prix ou une date, dire une panne, demander confirmation.
- `estate.js` : tout ce qui montre un bien, dans une liste ou sur sa page, et le chemin de l'une à l'autre.

Une page n'ajoute dans son propre fichier que ce qui lui est particulier.

- **Tailles** : `--tiny`, `--small`, texte normal, puis `--h3`, `--h2`, `--h1`. Seuls le prix, le logo, le nom d'un site, le titre d'une page vide et le menu d'un petit téléphone ont la leur.
- **Espacements** : `--s1` à `--s8`.
- **Arrondis** : `--round` pour un champ, `--card` pour une photo ou un bloc, `--full` pour un bouton.
- **Couleurs** : celles de `base.css`, qui existent toutes en clair et en sombre.
- **Police** : Hanken Grotesk, fournie avec Scout. Son fichier (`hanken-grotesk.woff2`) et sa licence libre (`hanken-grotesk.txt`) ne se séparent pas. Sans elle, les pages prennent celle de l'ordinateur, parfois plus large : laissez au texte la place de passer à la ligne.
- **Rien d'extérieur** : ni bibliothèque, ni police, ni image à télécharger ailleurs. Pas d'étape de compilation : on modifie un fichier, on recharge.
- **Navigateurs** : Chrome ou Edge 123, Firefox 121, Safari 17.5, et les versions suivantes. Une nouveauté plus récente ne doit rien casser quand elle manque.

## Écrire

- Vouvoyer. Phrases courtes, mots de tous les jours, chiffres exacts.
- Un bouton dit ce qu'il fait : « Garder », « Chercher maintenant ».
- Une panne dit ce qui se passe, puis quoi faire. Jamais un code d'erreur seul.
- Ce que l'annonce ne dit pas est « non précisé ». Ne rien supposer.
- Un mot pour une chose. « Note » désigne le texte que la personne écrit, jamais la [note](criteres.md#la-note) d'un bien : celle-ci se dit « Répond à 95 % de votre recherche ».
- Nombres, prix, surfaces et dates passent par `base.js` dans les pages (`euros`, `area`, `count`, `when`…) et par `scout/core/french.py` en Python.
- Dans le code, tapez des apostrophes et des espaces ordinaires. La page met seule les apostrophes courbes et les espaces insécables.

## Prévoir tous les cas

Chaque liste et chaque bloc existe en cinq versions : en chargement, vide, en panne, avec très peu de contenu, avec beaucoup trop. Une page qui attend montre des formes grises (`start(render, shapes)`). Une page vide dit pourquoi elle l'est et quoi faire (`empty`). Une panne propose de réessayer (`problem`).

Un geste ne fait rien disparaître : l'annonce triée laisse la place à une carte de même hauteur, qui garde sa photo, dit ce qui s'est passé et propose « Annuler ». Rien ne bouge sous la souris.

Une longue liste se replie. « Sources » montre les réseaux un par un, puis les agences par groupes fermés, avec leur nombre : on ouvre celui qui intéresse. Ce qui a un problème passe en premier à l'ouverture. Ensuite, aucune ligne ne change de place : celle qui change de groupe dit où elle est partie, et les nouvelles attendent derrière un bouton, « Voir 3 agences de plus ».

L'état se met à jour toutes les dix secondes. Cela ne doit ni déplacer la page, ni prendre la main sur ce que l'utilisateur écrit, ni faire relire par un lecteur d'écran ce qui n'a pas changé (`write`).

## Montrer ce qui vient de Claude

Claude se trompe parfois, met quelques secondes à répondre et peut manquer.

- **Avant** : la page dit ce qui part chez Claude, à côté du bouton qui l'envoie.
- **Pendant** : elle dit combien de temps compter. Le reste de la page marche toujours, et ce que la personne y change n'est pas remplacé sans lui demander.
- **Après** : ce que Claude a compris se relit et se corrige. Rien n'est enregistré avant l'accord de la personne. Ce qu'il a laissé de côté est affiché, avec la raison.
- **Preuve** : un avis porte les mots de l'annonce. Sans eux, c'est « rien trouvé dans son texte » : Claude a pu passer à côté.
- **Signature** : la page d'un bien dit que son résumé est écrit par Claude.
- **Sans Claude** : la page dit ce qui manque, et comment faire sans lui.

## La carte et « Autour de ce bien »

- Le fond de carte vient de l'IGN, en gris : la couleur reste aux photos. Sans lui, une phrase le dit et les repères restent.
- Un bien est une pastille de prix : blanche, noire quand la personne l'a gardé. Trop près d'une autre, elle devient un point. Des biens au même endroit exactement n'en font qu'une, « 3 biens », qui les nomme tous.
- Une adresse qui compte est une pastille noire à son nom. La zone cherchée n'est qu'un trait fin et un voile.
- Une position sûre à un kilomètre ou à la commune près se montre par un rond large, jamais par un point.
- Une petite carte dans une page ne retient ni la molette ni, sur un téléphone, le doigt qui fait défiler.
- Ce qui manque est dit avec sa raison. « Rien de connu » n'est jamais « aucun risque ».
- Les temps de trajet tiennent sur une ligne sous les surfaces, avec une voiture ou un marcheur. « ? » quand le temps manque.

## Les baisses de prix (« Baisses »)

- Le nombre dans le menu est noir, sans rouge : une bonne nouvelle, pas une alarme. Dans une fenêtre très étroite, il devient un point.
- Une ligne dit l'ancien prix et le pourcentage. Des étiquettes disent le reste : nouvelle baisse, remis en vente, depuis combien de jours.
- Un bien écarté parce que trop cher porte un bouton de plus, « Toujours trop cher » : il s'en va, et ne revient que s'il baisse encore.
- « Nouvelle baisse » reste affiché jusqu'à la prochaine visite de la page. Rien ne bouge sous les yeux : ce qui arrive entre-temps s'annonce en haut, avec « L'afficher ».
- Dans le doute, une question et deux annonces côte à côte : « C'est le même bien » ou « Ce sont deux biens ». Celle qui est partie est grise.
- « Pour négocier » donne des repères, jamais un conseil ni une promesse.
- Six pages dans le menu : dans une fenêtre étroite, on lit « Recherche », et un lecteur d'écran dit toujours « Ma recherche ».

## Les trajets (« Ma recherche »)

- « Vos trajets » suit « Où ? ». Une adresse par bloc, même grille qu'un critère : les trois niveaux à droite, absents tant que le temps est « Seulement l'afficher ».
- Une adresse retirée laisse une ligne grise à sa place, avec « Annuler », jusqu'à l'enregistrement. Le clavier va sur la ligne, pas sur le bouton.
- À cinq adresses, « Ajouter une adresse » laisse la place à la raison.
- Service d'adresses en panne : la recherche s'enregistre sans ce trajet, qui reste à l'écran, et la page le dit.
- Avant d'écrire des adresses dans un fichier, demander : sans (bouton noir), avec, ou annuler.

## Les services publics (« Sources »)

- « Données publiques » : une ligne par service, comme un site. Dessous, à quoi il sert et ce qu'il voit, toujours affichés.
- Scout arrêté, en pause ou muet : aucune promesse de nouvel essai (`waiting`, `sources.js`).

## Prévoir les gestes rapides

On trie vite, dans plusieurs onglets, et on ferme la page sans attendre.

- **Double clic** : le second clic ne touche pas ce qui a pris la place du bouton, une touche Entrée restée enfoncée non plus. `start` s'en charge partout. Un bouton qui défait son propre geste, comme une raison d'écarter, passe aussi par `once`.
- **Bouton de la souris enfoncé** : rien ne bouge à ce moment-là. Une mise en page qui dépend de `:focus-visible` ou de `:active` déplace les boutons sous le pointeur, et le clic se perd.
- **Page fermée aussitôt** : un choix passe par `queue`, qui envoie le dernier vœu de l'utilisateur quand la page se ferme. Le serveur écrit les décisions une par une, dans leur ordre d'arrivée. Tant que la réponse n'est pas venue, ce vœu est aussi noté dans l'onglet (`scout-late`) : la page suivante le redit avant toute lecture, sinon elle afficherait le choix d'avant sur un ordinateur lent.
- **Plusieurs onglets** : ce qui change dans l'un se voit dans les autres (`tellOthers`, `onOthers`). Une page ouverte depuis des heures ne renvoie jamais un vieux choix.
- **Deux clics de suite** : l'étape et le cœur partent ensemble. Le second clic part de ce que l'utilisateur voit, pas de ce que le serveur a déjà enregistré : sinon, il annulerait le premier.
- **Chiffres** : après un tri, ils viennent du serveur. La page ne les calcule pas.
- **Alerte** : elle reste jusqu'à ce qu'on la ferme, et un lecteur d'écran ne la dit qu'une fois.

## Accessible à tous

- Tout se fait au clavier, dans l'ordre de lecture, avec un contour visible. Dans la grille, les flèches vont où elles pointent, quel que soit le nombre de biens par rangée. Celles des photos sont pour la souris et le doigt : au clavier, l'album est sur la fiche.
- Quand un élément disparaît, le clavier reprend à un endroit logique, jamais en haut de la page sans raison, ni sur un bouton qu'un second appui déclencherait.
- La liste ne défile seule que pour montrer en entier le bien atteint au clavier. Jamais quand la fenêtre revient au premier plan : le clic tomberait sur un autre bien.
- Dans une fenêtre de moins de 30rem de haut, rien ne reste collé à l'écran. C'est ce que voit une personne qui agrandit la page quatre fois.
- Une pastille collée à l'écran ne cache pas ce que le clavier vient d'atteindre : la page garde sa hauteur en réserve (`scroll-padding`).
- Rien ne déborde à 320 pixels de large, ni quand le texte est agrandi deux fois.
- Contraste d'au moins 4,5 pour un texte, 3 pour le bord d'un champ ou un signe.
- Windows peut imposer ses propres couleurs. Les fonds gris disparaissent alors : ce qui est choisi se voit par son bord (`forced-colors`, à la fin de `base.css`).
- Une zone à cliquer mesure au moins 24 pixels de côté.
- Les vrais éléments d'abord : `button`, `a`, `label`, `table`, `dialog`.

## Fermé aux textes des annonces

N'importe qui peut écrire une annonce. Aucun texte ne devient donc du code : les éléments se créent un par un avec `h`. `innerHTML`, scripts et styles dans la page sont interdits, et le navigateur les refuse. Les photos viennent de leur propre site, qui ne sait pas d'où vient la visite. Celles de la démonstration sont dessinées par Scout (`scout/demo/photos.py`).

## Voir et vérifier

```sh
scout demo           # des annonces inventées, des agences de toute sorte, un site qui refuse
scout demo --blank   # comme au premier jour, sans recherche
```

Avant de proposer un changement :

- [ ] Fait au clavier seul, du début à la fin
- [ ] Vu à 320 pixels de large, puis en grand
- [ ] Vu en clair et en sombre
- [ ] Vu avec `--blank`, et pendant une panne : arrêtez `scout demo`, puis cliquez
- [ ] `python -m pytest tests/dashboard` passe : il refuse aussi le code dans la page et les adresses extérieures. Sans Chrome, Chromium ni Edge, il saute les essais dans un vrai navigateur (`test_pages.py`)
