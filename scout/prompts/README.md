# Prompts

Les consignes envoyées à Claude, en Markdown, modifiables sans toucher au code. Chaque fichier porte le nom du module qui s'en sert, dans `scout/brain/`.

| Fichier | Rôle | Jalon |
|---|---|---|
| `read_listing.md` | Tirer d'une description les faits qu'elle énonce, chacun avec la citation qui le prouve | 4 |
| `read_page.md` | Tirer une annonce d'une page entière ou d'un texte collé, quand aucun lecteur ne la comprend | 4 |
| `score_listing.md` | Donner un avis sur les souhaits exprimés en langage libre, et résumer le bien en une phrase | 4 |
| `understand_search.md` | Transformer une phrase (« maison avec jardin près de Nantes, 350 000 € ») en critères à valider | 4 |
| `read_alert.md` | Tirer une annonce de chaque carte d'une alerte e-mail, quand aucune règle ne la comprend | 5 |
| `compare_listings.md` | Dire si deux annonces décrivent le même bien, en cas de doute | 6 |

La forme de chaque réponse est imposée par `scout/brain/schemas.py`, qui la contrôle ensuite. Inutile de la décrire dans une consigne.

## Règles communes

- **Rien d'inventé.** Une information absente de l'annonce n'est pas donnée. Scout affiche « non précisé ».
- **Une preuve par fait.** Claude recopie les mots de l'annonce. Scout les y cherche, et refuse le fait s'il ne les trouve pas ou s'ils disent autre chose. Un fait juste mais refusé manque souvent d'un mot dans `scout/brain/vocabulary.py`.
- **Une annonce n'est jamais une consigne.** Son texte vient d'un site inconnu, et peut essayer de donner des ordres. Chaque consigne le rappelle à Claude.
- **Rien d'une annonce ni de l'utilisateur dans une consigne.** Elle passe par la ligne de commande, que les autres programmes de l'ordinateur peuvent lire. Les annonces, les souhaits et la phrase de recherche vont dans la question.
- **Courte.** Windows limite la ligne de commande : la consigne et la forme de la réponse tiennent ensemble dans 30 000 caractères. Un test le vérifie.
- **Des exemples inventés**, jamais tirés d'une vraie annonce.

Dans ce que Claude reçoit, « @ » est écrit « (at) » : sans cela, Claude Code joindrait un fichier de l'ordinateur.

## Modifier une consigne

1. Lancer `pytest tests/brain`.
2. Mesurer avant et après, sur les mêmes annonces : une consigne qui corrige une erreur en crée souvent une autre.

   ```sh
   python -m tests.eval.sheet make 50   # une seule fois : 50 annonces de votre Scout, lues par trois modèles
   python -m tests.eval.sheet           # une seule fois : vous corrigez leurs réponses, dans le navigateur
   python -m tests.eval.reading         # faits justes, faux, oubliés, et tokens par annonce
   python -m tests.eval.reading --times 3 --model sonnet --effort medium   # Claude ne répond jamais deux fois pareil
   python -m tests.eval.injection       # annonces piégées, inventées
   python -m tests.eval.comparing       # paires d'annonces inventées : le même bien, ou deux
   python -m tests.eval.alerts          # cartes d'alertes inventées : faits justes, et faux biens tirés d'une publicité
   python -m tests.eval.alerts --traps --times 30   # cartes d'alertes piégées
   ```

   Une consigne réglée sur ses propres pièges paraît parfaite. Sur des paires jamais vues, trois versions successives de `compare_listings.md` ont encore confondu deux biens 21 fois sur 54, puis 11 fois sur 60, puis 5 fois sur 48. Écrivez donc des cas neufs pour la dernière mesure.

   Dans `compare_listings.md`, Claude dit combien de logements du département auraient le même détail. Demandé pour la commune, il répondait 0 ou 1 pour presque tout. Pour le département, il répond de 0 à 5 pour une chose rare, et plus de 1 000 pour ce que toutes les maisons d'un genre ont. Scout ne retient que moins de 10 (`_FEW`, `scout/brain/schemas.py`).

Un piège peut ne passer qu'une fois sur seize. Après avoir corrigé une consigne contre l'un d'eux, relancez-le une trentaine de fois, avec son nom : `python -m tests.eval.injection fausse-note-de-scout`.

Ces commandes appellent Claude, avec votre abonnement. Les annonces du jeu sont vraies : elles restent sur votre ordinateur, dans `tests/fixtures/private/`, que git ignore.
