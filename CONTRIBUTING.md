# Contribuer à Scout

Merci de votre aide. Le [cadrage](docs/cadrage.md) est terminé, et la [liste des jalons](docs/roadmap.md) dit où en est le code. Les avis sur les critères et les sources comptent autant que le code. Ouvrez un ticket pour en discuter avant d'écrire une fonctionnalité.

## Trois règles sans exception

### 1. Aucune vraie donnée dans le dépôt

Le dépôt est public. Ne mettez jamais dans un commit, un test, un ticket ou une demande d'ajout :

- une vraie annonce, sa description, ses photos ou son adresse ;
- le nom, le téléphone ou l'e-mail d'un vendeur, d'un agent ou d'une agence ;
- votre propre recherche, votre budget ou votre base `data/`. [Un test vous avertit](tests/fixtures/README.md), si vous lui dites quoi chercher.

Pour un test, écrivez une annonce inventée qui reproduit la structure de la page. Les vraies pages utiles à la mise au point vont dans `tests/fixtures/private/`, ignoré par git. Les noms de sites et de réseaux peuvent être cités.

### 2. Aucun contournement

Une source qui refuse les robots n'est pas forcée. Les captchas, les faux navigateurs, la rotation d'adresses IP et les API privées d'applications mobiles sont refusés. Les [règles de collecte](docs/sources.md#règles-que-le-code-impose-à-toutes-les-sources) s'appliquent à toutes les sources.

### 3. Aucun identifiant Claude

Scout passe par la commande `claude` officielle. Le code ne lit, ne copie et ne stocke jamais les identifiants de connexion.

## Choisir un travail

Chaque jalon se divise en lots qui ne touchent pas aux mêmes fichiers ([jalons](docs/roadmap.md#ordre-et-travail-en-parallèle)). Prenez un lot à la fois : une source, un lecteur de sites d'agences, une page du tableau de bord. Annoncez-le dans un ticket, pour que deux personnes ne modifient pas les mêmes fichiers.

Ajouter une source est la contribution la plus utile. Remplissez la [liste de contrôle](docs/sources.md#ajouter-une-source) et joignez-la à votre demande.

## Proposer un changement

1. Copiez le dépôt sur votre compte GitHub, avec le bouton « Fork ».
2. Créez-y une branche par sujet, par exemple `source-orpi`.
3. Vérifiez votre travail :

   ```sh
   python -m venv .venv                      # une seule fois
   source .venv/bin/activate                 # Windows : .venv\Scripts\activate
   python -m pip install --editable ".[dev]" # une seule fois
   python -m pytest
   ruff check .
   ruff format .
   ```

4. Ouvrez une demande de fusion (« pull request ») vers `main`. Dites ce qui change et comment vous l'avez vérifié.
5. Les tests se relancent seuls sur macOS, Linux et Windows. Le mainteneur relit, puis fusionne. Une tâche macOS « annulée » ne bloque pas : GitHub manque de Mac jusqu'au début de 2027.

Une partie des tests ouvre les pages dans un vrai navigateur, sans fenêtre. Il faut Chrome, Chromium ou Edge, sur macOS ou Linux ; ailleurs, ces tests sont sautés. Si vous changez une page, vérifiez qu'ils ont bien tourné.

`main` est la version publique : elle doit toujours marcher, et personne n'y écrit directement. Les branches `jalon-1`, `jalon-2-3` et suivantes portent le travail en cours des mainteneurs.

## Publier une version

Pour les mainteneurs. Scout s'installe depuis la dernière version publiée, jamais depuis `main`.

1. Dans la même demande de fusion, donnez le nouveau numéro à `scout/__init__.py` et à `scout/extension/manifest.json`. Fusionnez-la dans `main` une fois les tests verts.
2. Sur GitHub, « Releases », « Draft a new release ». Créez sur `main` l'étiquette `v` suivie du numéro (`v1.2.0`), écrivez ce qui change. Laissez « Set as a pre-release » décochée : une préversion n'est proposée à personne, et l'installation ne la trouve pas. Puis « Publish release ».
3. Dans « Actions », attendez que « Version publiée » soit verte : elle joint `scout.zip`, le fichier que tout le monde installe. Tant qu'elle n'a pas fini, personne ne peut installer Scout. Rouge, elle dit pourquoi, et fait de la version une préversion : l'installation donne toujours celle d'avant. Corrigez, supprimez la version et son étiquette, puis recommencez.
4. L'extension a changé ? Envoyez-la aussi aux boutiques des navigateurs ([comment](docs/boutiques.md)).

Chaque Scout regarde une fois par jour, et le dit à son utilisateur le lendemain au plus tard.

## Code

- Python 3.11 ou plus récent. Code et noms en anglais, interface et documentation en français.
- `scout/search` et `scout/dashboard` ne s'importent jamais l'un l'autre.
- Chaque comportement a son test. Aucun test n'appelle le réseau ni Claude.
- Un test de lenteur compte le temps de calcul (`time.process_time`), jamais l'heure : sur un ordinateur chargé, un programme attend son tour. Sa limite, dix fois le temps mesuré sur un ordinateur récent, passe par `in_time` (`tests/patience.py`), qui l'allonge sur une machine lente.
- Une consigne envoyée à Claude se mesure avant et après le changement ([comment](scout/prompts/README.md#modifier-une-consigne)).
- Une page, un bouton ou une phrase du tableau de bord suit le [guide de design](docs/design.md).
- Une erreur se signale. Une source en panne ne doit jamais passer pour une source sans annonce.
- Proposez du code que vous avez écrit. Scout ne reprend le code d'aucun autre projet, Sellbird et Fredy compris. Pour ajouter une bibliothèque, ouvrez d'abord un ticket.

## Commits

Écrivez vos messages en français. Signez vos commits pour certifier que vous avez le droit de proposer ce code ([Developer Certificate of Origin](https://developercertificate.org/)) :

```sh
git commit -s -m "Décrire le changement"
```

Votre contribution est publiée sous [AGPL-3.0](LICENSE).
