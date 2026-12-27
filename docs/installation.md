# Installer Scout

> **Scout est en construction.** Aujourd'hui, il cherche chez [dix-sept réseaux](sources.md#état-des-sources) et dans les agences de votre secteur, trie selon vos critères et fait lire les descriptions à Claude. Leboncoin et SeLoger viendront ensuite : voir les [jalons](roadmap.md).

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
| Une vingtaine de petites bibliothèques | Lire les sites, afficher le tableau de bord | [PyPI](https://pypi.org/), le catalogue public de Python |
| La commande `claude`, si elle manque ou date d'avant la version 2.1.273 | Parler à Claude. L'application Claude seule ne suffit pas à Scout | [Anthropic](https://code.claude.com/docs/fr/setup) |

Sans la commande `claude`, l'ensemble occupe environ 160 Mo. Tout reste dans votre dossier personnel, désigné ici par `~`. `uv` ajoute aussi une ligne aux réglages de votre terminal, pour qu'il trouve la commande `scout`.

| | macOS | Windows | Linux |
|---|---|---|---|
| Programmes | `~/.local/bin` et `~/.local/share/uv` | `%USERPROFILE%\.local\bin` et `%APPDATA%\uv` | `~/.local/bin` et `~/.local/share/uv` |
| Vos données | `~/Library/Application Support/Scout` | `%LOCALAPPDATA%\Scout` | `~/.local/share/scout` |

## Votre première recherche

1. Dans un terminal ([comment l'ouvrir](#installer-à-la-main)), tapez `scout run` et laissez cette fenêtre ouverte : c'est elle qui cherche.
2. Dans une autre fenêtre, tapez `scout dashboard`. Le tableau de bord s'ouvre dans votre navigateur. Lui aussi s'arrête quand on ferme sa fenêtre.
3. Dans « Ma recherche », écrivez ce que vous cherchez en une phrase, par exemple « maison avec jardin à 15 km de Nantes, 350 000 € maximum ». Claude remplit le formulaire, vous corrigez, vous enregistrez. Vous pouvez aussi le remplir vous-même : seuls le type de bien, le lieu et le budget sont indispensables.
4. Scout part chercher. Les annonces arrivent une à une dans « Nouveautés », sous « Déjà en ligne » pour commencer. Claude lit celles qui peuvent convenir : la phrase qui les résume arrive un peu après elles.

Scout va lentement, pour ne gêner aucun site : trois secondes entre deux pages, 300 pages par site et par jour. Pour une grande zone, il lui faut donc plusieurs jours pour tout lire. Les nouvelles annonces, elles, passent en premier.

Pour regarder sans rien chercher, tapez `scout demo` : le même tableau de bord, sur des annonces inventées, sans laisser de trace.

## Ce que Scout consomme

Chercher ne consomme rien : c'est votre ordinateur qui ouvre les sites. Seul ce que Scout demande à Claude compte dans votre abonnement : lire une annonce, la résumer, la comparer à une autre qui lui ressemble, ou comprendre la recherche que vous écrivez en une phrase. Claude ne lit que les annonces qui peuvent vous convenir. Il n'y revient que si leur page change ou si vous changez vos souhaits.

Mesuré le 24 décembre 2026 sur de vraies annonces, avec un abonnement Max : 96 annonces lues et 85 biens résumés en onze minutes, pour moins d'un point de la limite de 5 heures. Un abonnement Pro a une limite plus basse : la même lecture y prend une plus grande part. Les souhaits libres comptent aussi : avec vingt, le maximum, Claude écrit presque deux fois plus pour les mêmes annonces.

Les premiers jours sont les plus chargés, car Claude lit ce qui est déjà en ligne. Une recherche très large peut aussi lui donner des centaines d'annonces par jour. Dans tous les cas, Scout s'arrête à 80 % de la limite et reprend après la remise à zéro. La page « État » dit ce qu'il a demandé à Claude depuis sept jours.

## Les commandes de Scout

Elles se tapent dans un terminal, la fenêtre où l'on écrit des commandes ([comment l'ouvrir](#installer-à-la-main)).

| Commande | Effet |
|---|---|
| `scout status` | Dit si Scout marche, où en est votre consommation Claude et ce qu'il reste à régler |
| `scout login` | Ouvre la connexion officielle à Claude. Le compte choisi devient aussi celui de Claude Code sur cet ordinateur |
| `scout run` | Cherche tant que la fenêtre reste ouverte. `Ctrl` + `C` l'arrête |
| `scout dashboard` | Ouvre le tableau de bord tant que la fenêtre reste ouverte. `Ctrl` + `C` l'arrête, sans arrêter la recherche |
| `scout demo` | Montre Scout sur des annonces inventées |

Le seuil d'arrêt et le rythme des passages se règlent, si besoin, dans un fichier `scout.yaml` à placer dans le dossier de vos données ([réglages possibles](architecture.md#réglages-techniques)). Scout le lit à son lancement.

## Mettre à jour

Écrivez à Claude Code :

> Mets à jour Scout depuis https://github.com/G-RELIQUET/Scout.

Arrêtez d'abord Scout et son tableau de bord, avec `Ctrl` + `C` dans chaque fenêtre. Vos données sont conservées.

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
| Scout est arrêté à 80 % | C'est voulu, pour vous laisser de quoi travailler ([ce que Scout consomme](#ce-que-scout-consomme)). Il reprend seul après la remise à zéro, si sa fenêtre est restée ouverte |
| Scout dit qu'il tourne déjà | Une autre fenêtre le fait tourner. Gardez-la, ou arrêtez-la avec `Ctrl` + `C` |
| Le navigateur demande d'ouvrir Scout depuis le terminal | Tapez `scout dashboard`. Lui seul donne à votre navigateur la clé du tableau de bord |
| Le tableau de bord s'affiche mal ou sans couleurs | Mettez votre navigateur à jour. Il faut Chrome ou Edge 123, Firefox 121, Safari 17.5, ou une version plus récente |
| Le tableau de bord ne répond plus | Sa fenêtre de terminal a été fermée. Tapez de nouveau `scout dashboard` |
| Des annonces n'ont pas leur phrase de résumé | Claude ne les a peut-être pas encore lues : la page « État » dit s'il est en train de lire, et ce qui l'en empêche. Sinon, l'annonce n'a pas de description, Claude n'y est pas arrivé après trois essais, ou Scout a refusé sa phrase, par exemple pour un contact ou un chiffre qui n'est pas dans l'annonce |
| Aucune annonce n'arrive | Regardez la page « État ». Scout est arrêté : tapez `scout run`. Sinon, votre recherche est peut-être trop stricte : l'onglet « Écartées par Scout » dit quel critère écarte le plus |
| Un site a refusé Scout | Scout n'insiste pas. Il réessaie le lendemain, puis une fois par semaine. Les autres sites continuent |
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

Pour mettre à jour, arrêtez Scout et son tableau de bord, puis retapez la ligne de l'étape 4.

## Tout enlever à la main

1. **Arrêtez Scout et son tableau de bord** avec `Ctrl` + `C` dans leurs fenêtres, puis tapez dans un terminal :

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
