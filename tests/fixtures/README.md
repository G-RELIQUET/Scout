# Exemples pour les tests

Uniquement des annonces **inventées**, qui reproduisent la structure d'une vraie page ou d'un vrai e-mail : mêmes balises, contenu fictif, domaine en `.example`.

Une vraie page ou un vrai e-mail utile à la mise au point va dans `private/`, ignoré par git.

Pour que votre propre recherche n'arrive jamais dans le dépôt, écrivez dans `private/never_publish.txt` ce qui ne doit pas y figurer, un mot ou un montant par ligne : votre ville, votre budget, votre nom. Un test échoue alors dès qu'un fichier public en contient un.
