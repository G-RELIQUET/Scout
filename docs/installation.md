# Installer Scout

> **Scout est en construction.** Aujourd'hui, il tourne à vide : il lit votre consommation Claude et s'arrête à 80 % de votre limite de 5 heures. Il ne cherche encore aucune annonce. La suite est dans les [jalons](roadmap.md).

## La phrase à écrire

Il vous faut un ordinateur (macOS 13 ou plus récent, Windows 10 ou 11, Linux) et un abonnement Claude payant. Le compte gratuit ne donne pas accès à Claude Code ([offres](https://claude.com/fr/pricing)).

1. Ouvrez Claude Code **sur votre ordinateur**. Le plus simple est l'[application Claude](https://code.claude.com/docs/fr/desktop-quickstart) : onglet « Code », environnement « Local », puis un dossier de votre choix, même vide. Claude Code dans un terminal convient aussi.
2. Écrivez :

   > Installe Scout depuis https://github.com/G-RELIQUET/Scout et guide-moi.

3. Répondez à ses questions.

## Ce qui va se passer

1. Claude regarde ce qui est déjà installé, sans rien changer.
2. Il vous dit quels programmes il doit ajouter et d'où ils viennent, puis attend votre accord.
3. Il installe Scout et vérifie qu'il répond.
4. Si personne n'est connecté à Claude, il ouvre la page de connexion dans votre navigateur.
5. Il vous dit où vous en êtes.

Claude Code peut aussi vous demander d'autoriser une commande avant de la lancer. C'est sa protection habituelle.

Deux réflexes à garder :

- **N'écrivez aucun mot de passe ni code dans la conversation.** La connexion se fait dans votre navigateur.
- **Ne donnez pas le mot de passe d'administrateur de l'ordinateur.** Scout n'en a pas besoin. Si une fenêtre le réclame, refusez et demandez pourquoi à Claude.

## Ce qui est installé, et où

| Quoi | À quoi ça sert | D'où ça vient |
|---|---|---|
| `uv` | Installer Scout et le mettre à jour | [Astral](https://docs.astral.sh/uv/), son éditeur |
| Python 3.13 | Le langage dans lequel Scout est écrit. C'est une copie à part, qui ne change rien à celle de votre ordinateur | Version préparée par Astral, téléchargée par `uv` |
| Scout | Le programme lui-même | [Sa page GitHub](https://github.com/G-RELIQUET/Scout) |
| PyYAML | Une petite bibliothèque dont Scout a besoin | [PyPI](https://pypi.org/project/PyYAML/), le catalogue public de Python |
| La commande `claude`, si elle manque ou date d'avant la version 2.1.273 | Parler à Claude. L'application Claude seule ne suffit pas à Scout | [Anthropic](https://code.claude.com/docs/fr/setup) |

Sans la commande `claude`, l'ensemble occupe environ 100 Mo. Tout reste dans votre dossier personnel, désigné ici par `~`. `uv` ajoute aussi une ligne aux réglages de votre terminal, pour qu'il trouve la commande `scout`.

| | macOS | Windows | Linux |
|---|---|---|---|
| Programmes | `~/.local/bin` et `~/.local/share/uv` | `%USERPROFILE%\.local\bin` et `%APPDATA%\uv` | `~/.local/bin` et `~/.local/share/uv` |
| Vos données | `~/Library/Application Support/Scout` | `%LOCALAPPDATA%\Scout` | `~/.local/share/scout` |

## Les commandes de Scout

Elles se tapent dans un terminal, la fenêtre où l'on écrit des commandes ([comment l'ouvrir](#installer-à-la-main)).

| Commande | Effet |
|---|---|
| `scout status` | Dit si Scout marche, où en est votre consommation Claude et ce qu'il reste à régler |
| `scout login` | Ouvre la connexion officielle à Claude. Le compte choisi devient aussi celui de Claude Code sur cet ordinateur |
| `scout run` | Fait tourner Scout tant que la fenêtre reste ouverte. `Ctrl` + `C` l'arrête |

Pour l'instant, `scout status` montre des passages « à vide » : Scout n'a encore rien à relever.

Le seuil d'arrêt et le rythme des passages se règlent, si besoin, dans un fichier `scout.yaml` à placer dans le dossier de vos données ([réglages possibles](architecture.md#réglages-techniques)). Scout le lit à son lancement.

## Mettre à jour

Écrivez à Claude Code :

> Mets à jour Scout depuis https://github.com/G-RELIQUET/Scout.

Vos données sont conservées.

## Désinstaller

Écrivez à Claude Code :

> Désinstalle Scout en suivant https://github.com/G-RELIQUET/Scout.

Il vous demandera séparément s'il faut effacer vos données, puis retirer `uv`. Vous pouvez aussi [tout enlever à la main](#tout-enlever-à-la-main).

## Quand ça bloque

| Ce que vous voyez | Que faire |
|---|---|
| `command not found`, ou « scout » n'est pas reconnu | Fermez toutes les fenêtres de terminal et rouvrez-en une. Si rien ne change, tapez `uv tool update-shell` et recommencez |
| Scout ne trouve pas Claude | Il lui manque la commande `claude`. Installez-la avec le [guide officiel](https://code.claude.com/docs/fr/terminal-guide), puis tapez `scout login` |
| Scout dit que personne n'est connecté | Tapez `scout login` et connectez-vous dans la page qui s'ouvre. Si elle affiche un code, collez-le dans le terminal et nulle part ailleurs |
| Scout ne voit pas d'abonnement | Vous êtes peut-être connecté avec un autre compte : tapez `scout login` et choisissez celui qui a l'abonnement |
| Scout n'arrive pas à lire votre consommation | Vérifiez votre connexion Internet. Si le message reste, tapez `claude update`, puis `scout login`. En attendant, Scout n'utilise pas Claude |
| Scout est arrêté à 80 % | C'est voulu, pour vous laisser de quoi travailler. Il reprend seul après la remise à zéro, si sa fenêtre est restée ouverte |
| Scout dit qu'il tourne déjà | Une autre fenêtre le fait tourner. Gardez-la, ou arrêtez-la avec `Ctrl` + `C` |
| Scout ne donne plus de nouvelles | S'il vient de démarrer, attendez une minute. Sinon, lisez ce que dit sa fenêtre, fermez-la, puis tapez `scout run` |
| Scout dit que son dossier a été déplacé | Remettez ce dossier à sa place, puis tapez `scout run`. Sans lui, Scout repart de zéro |
| Un changement dans `scout.yaml` reste sans effet | Arrêtez Scout avec `Ctrl` + `C`, puis tapez `scout run` |
| Un téléchargement échoue | Vérifiez votre connexion et réessayez. Le réseau d'une entreprise peut bloquer ces adresses : essayez ailleurs ou demandez au service informatique |

Pour tout le reste, écrivez à Claude Code : « Scout ne marche pas. Répare-le en suivant https://github.com/G-RELIQUET/Scout. »

Vous pouvez aussi ouvrir un [ticket](https://github.com/G-RELIQUET/Scout/issues). Il est public : n'y mettez ni votre recherche, ni une vraie annonce, ni des coordonnées.

## Installer à la main

1. **Ouvrez un terminal.**
   - macOS : `Cmd` + `Espace`, tapez « Terminal », puis `Entrée`.
   - Windows : `Windows` + `X`, puis « Terminal » ou « Windows PowerShell ».
   - Linux : `Ctrl` + `Alt` + `T` sur la plupart des systèmes.
2. **Installez `uv`.** Collez la ligne de votre système, puis `Entrée`.

   macOS et Linux :

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   Linux, si `curl` est absent :

   ```sh
   wget -qO- https://astral.sh/uv/install.sh | sh
   ```

   Windows :

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. **Fermez ce terminal et ouvrez-en un autre.** Il connaîtra `uv`.
4. **Installez Scout.** La ligne est la même partout :

   ```sh
   uv tool install --reinstall --managed-python --python 3.13 "scout-immo @ https://github.com/G-RELIQUET/Scout/archive/refs/heads/main.zip"
   ```

   Ne tapez pas `pip install scout` : ce nom appartient à un autre projet.
5. **Vérifiez.**

   ```sh
   scout status
   ```

   S'il reste quelque chose à régler, Scout le dit. Voir [Quand ça bloque](#quand-ça-bloque).

Pour mettre à jour, arrêtez Scout et retapez la ligne de l'étape 4.

## Tout enlever à la main

1. **Arrêtez Scout** avec `Ctrl` + `C` dans sa fenêtre, puis tapez dans un terminal :

   ```sh
   uv tool uninstall scout-immo
   ```

2. **Vos données.** Mettez à la corbeille le dossier indiqué [plus haut](#ce-qui-est-installé-et-où). Pour le trouver, collez son adresse, sans le dernier mot, dans le Finder (menu Aller, « Aller au dossier… »), ou dans la barre d'adresse de l'Explorateur sur Windows et du gestionnaire de fichiers sur Linux.
3. **`uv` et sa copie de Python**, si vous ne vous en servez pas pour autre chose. `uv tool list` doit répondre `No tools installed`.

   macOS et Linux :

   ```sh
   uv cache clean
   rm -r "$(uv python dir)" "$(uv tool dir)"
   rm ~/.local/bin/uv ~/.local/bin/uvx
   ```

   Windows :

   ```powershell
   uv cache clean
   Remove-Item -Recurse "$(uv python dir)", "$(uv tool dir)"
   Remove-Item "$HOME\.local\bin\uv.exe", "$HOME\.local\bin\uvx.exe", "$HOME\.local\bin\uvw.exe"
   ```

4. **Les dernières traces.** Sur macOS et Linux, supprimez les dossiers `~/.config/uv`, `~/.cache/uv` et `~/.local/share/uv`. Sur Windows, `%LOCALAPPDATA%\uv` et `%APPDATA%\uv`.

   Il reste la ligne que `uv` a ajoutée aux réglages du terminal : `. "$HOME/.local/bin/env"`, dans `~/.zshrc`, `~/.profile` ou un fichier voisin. Gardez-la si `~/.local/bin` contient encore un programme, `claude` par exemple, car elle sert aussi à le trouver. Sinon, retirez-la, puis supprimez les fichiers `env` et `env.fish` de ce dossier, et `~/.config/fish/conf.d/uv.env.fish`. Sur Windows, la même précaution vaut pour l'entrée `.local\bin` de la variable `Path`.

La commande `claude` s'enlève avec son [guide officiel](https://code.claude.com/docs/fr/setup#uninstall-claude-code).
