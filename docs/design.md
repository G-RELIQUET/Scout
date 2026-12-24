# Design du tableau de bord

Pour qui ajoute une page, un bouton ou une phrase. Le tableau de bord s'adresse à des personnes qui cherchent un logement, pas à des techniciens : tout doit se comprendre sans aide.

## L'idée : un sentier balisé

Scout ouvre la marche et laisse des signes derrière lui, comme sur les sentiers français : le vert et le jaune, un trait de peinture sous la page où l'on est, les deux traits du logo.

| Signe | Pour un bien | Pour l'utilisateur |
|---|---|---|
| Coche | Répond au critère | Garder |
| Croix | N'y répond pas | Écarter |
| Point d'interrogation | L'annonce n'en dit rien : à vérifier | Demander à l'agence |

Les deux traits des sentiers ne servent qu'au logo : à côté d'un critère, on les prenait pour une pause.

| Couleur | Rôle | Variable |
|---|---|---|
| Vert sapin | Agir, choisir, convenir | `--act` |
| Jaune des balises | Ce qui est nouveau, en cours, ou cité mot pour mot | `--blaze` |
| Rouge | Une panne, une suppression, un critère non rempli | `--alert` |

Une couleur ne porte jamais seule une information : un mot ou un signe la double toujours. Pas de dégradé, pas d'emoji, pas de décor qui n'apprend rien.

## Partir de l'existant

- `base.css` : couleurs, espacements, tailles de texte, boutons, champs, étiquettes, tableaux, messages. La liste est en tête du fichier.
- `base.js` : créer un élément, interroger l'API, écrire un prix ou une date, dire une panne, demander confirmation.
- `estate.js` : tout ce qui montre un bien, dans une liste ou sur sa page, et le chemin de l'une à l'autre.

Une page n'ajoute dans son propre fichier que ce qui lui est particulier.

- **Tailles** : `--tiny`, `--small`, texte normal, puis `--h3`, `--h2`, `--h1`. Aucune autre.
- **Espacements** : `--s1` à `--s8`.
- **Couleurs** : celles de `base.css`, qui existent toutes en clair et en sombre. Les lettres du DPE gardent leurs couleurs officielles.
- **Rien d'extérieur** : ni bibliothèque, ni police, ni image à télécharger. Pas d'étape de compilation : on modifie un fichier, on recharge.
- **Navigateurs** : Chrome ou Edge 123, Firefox 121, Safari 17.5, et les versions suivantes. Une nouveauté plus récente ne doit rien casser quand elle manque.

## Écrire

- Vouvoyer. Phrases courtes, mots de tous les jours, chiffres exacts.
- Un bouton dit ce qu'il fait : « Garder », « Chercher maintenant ».
- Une panne dit ce qui se passe, puis quoi faire. Jamais un code d'erreur seul.
- Ce que l'annonce ne dit pas est « non précisé ». Ne rien supposer.
- Nombres, prix, surfaces et dates passent par `base.js` dans les pages (`euros`, `area`, `count`, `when`…) et par `scout/core/french.py` en Python.
- Dans le code, tapez des apostrophes et des espaces ordinaires. La page met seule les apostrophes courbes et les espaces insécables.

## Prévoir tous les cas

Chaque liste et chaque bloc existe en cinq versions : en chargement, vide, en panne, avec très peu de contenu, avec beaucoup trop. Une page qui attend montre des formes grises (`start(render, shapes)`). Une page vide dit pourquoi elle l'est et quoi faire (`empty`). Une panne propose de réessayer (`problem`).

Un geste ne fait rien disparaître : à la place de l'annonce triée, une bande de même hauteur dit ce qui s'est passé et propose « Annuler ». Rien ne bouge sous la souris.

L'état se met à jour toutes les dix secondes. Cela ne doit ni déplacer la page, ni prendre la main sur ce que l'utilisateur écrit, ni faire relire par un lecteur d'écran ce qui n'a pas changé (`write`).

## Prévoir les gestes rapides

On trie vite, dans plusieurs onglets, et on ferme la page sans attendre.

- **Double clic** : le second clic ne touche pas ce qui a pris la place du bouton, une touche Entrée restée enfoncée non plus. `start` s'en charge partout. Un bouton qui défait son propre geste, comme une raison d'écarter, passe aussi par `once`.
- **Bouton de la souris enfoncé** : rien ne bouge à ce moment-là. Une mise en page qui dépend de `:focus-visible` ou de `:active` déplace les boutons sous le pointeur, et le clic se perd.
- **Page fermée aussitôt** : un choix passe par `queue`, qui envoie le dernier vœu de l'utilisateur quand la page se ferme. Le serveur écrit les décisions une par une, dans leur ordre d'arrivée.
- **Plusieurs onglets** : ce qui change dans l'un se voit dans les autres (`tellOthers`, `onOthers`). Une page ouverte depuis des heures ne renvoie jamais un vieux choix.
- **Chiffres** : après un tri, ils viennent du serveur. La page ne les calcule pas.
- **Alerte** : elle reste jusqu'à ce qu'on la ferme, et un lecteur d'écran ne la dit qu'une fois.

## Accessible à tous

- Tout se fait au clavier, dans l'ordre de lecture, avec un contour visible.
- Quand un élément disparaît, le clavier reprend à un endroit logique, jamais en haut de la page sans raison, ni sur un bouton qu'un second appui déclencherait.
- La liste ne défile seule que pour montrer en entier le bien atteint au clavier. Jamais quand la fenêtre revient au premier plan : le clic tomberait sur un autre bien.
- Dans une fenêtre de moins de 30rem de haut, rien ne reste collé à l'écran. C'est ce que voit une personne qui agrandit la page quatre fois.
- Une bande collée à l'écran ne cache jamais ce que le clavier vient d'atteindre : la page garde sa hauteur en réserve (`scroll-padding`).
- Rien ne déborde à 320 pixels de large, ni quand le texte est agrandi deux fois.
- Contraste d'au moins 4,5 pour un texte, 3 pour le bord d'un champ ou un signe.
- Une zone à cliquer mesure au moins 24 pixels de côté.
- Les vrais éléments d'abord : `button`, `a`, `label`, `table`, `dialog`.

## Fermé aux textes des annonces

N'importe qui peut écrire une annonce. Aucun texte ne devient donc du code : les éléments se créent un par un avec `h`. `innerHTML`, scripts et styles dans la page sont interdits, et le navigateur les refuse. Les photos viennent de leur propre site, qui ne sait pas d'où vient la visite.

## Voir et vérifier

```sh
scout demo           # des annonces inventées, un site qui refuse
scout demo --blank   # comme au premier jour, sans recherche
```

Avant de proposer un changement :

- [ ] Fait au clavier seul, du début à la fin
- [ ] Vu à 320 pixels de large, puis en grand
- [ ] Vu en clair et en sombre
- [ ] Vu avec `--blank`, et pendant une panne : arrêtez `scout demo`, puis cliquez
- [ ] `python -m pytest tests/dashboard` passe : il refuse aussi le code dans la page et les adresses extérieures. Sans Chrome, Chromium ni Edge, il saute les essais dans un vrai navigateur (`test_pages.py`)
