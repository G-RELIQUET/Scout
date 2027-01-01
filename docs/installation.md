# Installer Scout

> **Scout est en construction.** Aujourd'hui, il cherche chez [dix-sept réseaux](sources.md#état-des-sources) et dans les agences de votre secteur, reçoit les annonces de [Leboncoin, SeLoger, PAP et Bien'ici](#leboncoin-seloger-pap-et-bienici) que vous lui faites parvenir, trie selon vos critères et fait lire les descriptions à Claude. La suite est dans les [jalons](roadmap.md).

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
- **Ne donnez pas le mot de passe d'administrateur de l'ordinateur.** Scout n'en a pas besoin. Si une fenêtre le réclame, refusez et demandez pourquoi à Claude. Une seule exception, plus tard : celle du trousseau de l'ordinateur, au moment où vous [branchez votre boîte aux alertes](guides/alertes.md#3-les-donner-à-scout).

## Ce qui est installé, et où

| Quoi | À quoi ça sert | D'où ça vient |
|---|---|---|
| `uv` | Installer Scout et le mettre à jour | [Astral](https://docs.astral.sh/uv/), son éditeur |
| Python 3.13 | Le langage dans lequel Scout est écrit. C'est une copie à part, qui ne change rien à celle de votre ordinateur | Version préparée par Astral, téléchargée par `uv` |
| Scout | Le programme lui-même | [Sa page GitHub](https://github.com/G-RELIQUET/Scout) |
| Entre 25 et 30 petites bibliothèques | Lire les sites, afficher le tableau de bord, ranger le mot de passe de votre boîte aux alertes dans le trousseau de l'ordinateur | [PyPI](https://pypi.org/), le catalogue public de Python |
| La commande `claude`, si elle manque ou date d'avant la version 2.1.273 | Parler à Claude. L'application Claude seule ne suffit pas à Scout | [Anthropic](https://code.claude.com/docs/fr/setup) |

Sans la commande `claude`, l'ensemble occupe environ 160 Mo. Tout reste dans votre dossier personnel, désigné ici par `~`. `uv` ajoute aussi une ligne aux réglages de votre terminal, pour qu'il trouve la commande `scout`.

| | macOS | Windows | Linux |
|---|---|---|---|
| Programmes | `~/.local/bin` et `~/.local/share/uv` | `%USERPROFILE%\.local\bin` et `%APPDATA%\uv` | `~/.local/bin` et `~/.local/share/uv` |
| Vos données | `~/Library/Application Support/Scout` | `%LOCALAPPDATA%\Scout` | `~/.local/share/scout` |

## Votre première recherche

En bref. Le [guide d'utilisation](guides/utiliser.md) détaille chaque étape, avec des images.

1. Dans [un terminal](#ouvrir-un-terminal), tapez `scout start`. Le tableau de bord s'ouvre dans votre navigateur.
2. Vous pouvez fermer le terminal : Scout continue sans lui, jusqu'à ce que vous l'arrêtiez avec `scout stop` ou que vous éteigniez l'ordinateur. Pour qu'il revienne tout seul avec l'ordinateur, page « État », « Démarrer Scout avec l'ordinateur ».
3. Cliquez sur « Commencer ». La page « Premiers pas » vous guide en quatre étapes : Claude, votre recherche, les alertes des grands sites, et ce que Scout fait sur votre ordinateur. Les deux premières suffisent. Chacune se coche toute seule, et vous pouvez y revenir depuis « État ».
4. Dans « Ma recherche », écrivez ce que vous cherchez en une phrase, par exemple « maison avec jardin à 15 km de Nantes, 350 000 € maximum ». Claude remplit le formulaire, vous corrigez, vous enregistrez. Vous pouvez aussi le remplir vous-même : seuls le type de bien, le lieu et le budget sont indispensables.
5. Scout part chercher. Les annonces arrivent une à une dans « Nouveautés », sous « Déjà en ligne » pour commencer. Claude lit celles qui peuvent convenir : la phrase qui les résume arrive un peu après elles.

Un nombre à côté de « Baisses », dans le menu : des biens qui vous intéressent coûtent moins qu'avant. Scout ne connaît que les prix vus depuis son installation : les premiers jours, cette page est vide.

Pour savoir sans ouvrir Scout qu'un bien est arrivé ou qu'un prix a baissé, page « État », « Me prévenir des nouveautés ». Votre ordinateur affiche alors une notification, une par demi-heure au plus, jamais entre 22 h et 8 h. Quand Scout est en pause, il attend la reprise pour vous prévenir.

Scout va lentement, pour ne gêner aucun site : trois secondes entre deux pages, 300 pages par site et par jour. Pour une grande zone, il lui faut donc plusieurs jours pour tout lire. Les nouvelles annonces, elles, passent en premier.

Pour regarder sans rien chercher, tapez `scout demo` : le même tableau de bord, sur des annonces inventées, sans laisser de trace.

## Leboncoin, SeLoger, PAP et Bien'ici

Scout n'ouvre jamais les pages de ces grands sites : ils refusent les robots. Leurs annonces lui arrivent par vous. Choisissez une façon, ou plusieurs :

| Façon | Ce que vous faites | Ce que vous y gagnez |
|---|---|---|
| **Leurs alertes e-mail** | Une fois : créer une adresse Gmail réservée à cela, la brancher dans la page « Sources », puis créer vos alertes sur chaque site avec cette adresse. [Le guide pas à pas](guides/alertes.md) | Leurs nouvelles annonces arrivent seules, tant que Scout tourne. Une alerte en dit moins qu'une annonce : des critères restent « à vérifier » |
| **L'extension du navigateur** | Une fois : l'ajouter à Chrome, Edge, Brave ou Opera. Ensuite, un clic sur l'icône de Scout devant une annonce. [Le guide pas à pas](guides/extension.md) | L'annonce entière, en une minute environ |
| **Le copier-coller** | Dans la page « Ajouter une annonce », coller le texte d'une annonce | La même chose, avec n'importe quel navigateur |

**Ne branchez pas votre boîte mail personnelle.** Un mot de passe de messagerie ouvre toute la boîte. Avec une adresse qui ne reçoit que des alertes, il n'y a rien d'autre à lire.

## Les services publics

Autour de chaque bien, Scout ajoute ce que disent trois services de l'État. Il ne leur envoie ni votre nom, ni votre recherche, et chacun se coupe dans la page « Sources ».

| Service | Ce qu'il apporte | Ce qu'il voit |
|---|---|---|
| Itinéraires de l'IGN | Le temps vers les adresses qui comptent pour vous, en voiture ou à pied, de cinq en cinq minutes. Ni bouchons, ni transports en commun | Ces adresses, sans leur nom |
| Ventes passées (DVF) | Le prix au m², comparé à celui des ventes récentes de la commune | Les communes. Jamais un bien |
| Géorisques | Inondation, sols argileux, pollution | L'endroit de chaque bien, à cent mètres près, ou seulement sa commune |

Le fond des cartes vient aussi de l'IGN. C'est votre navigateur qui le demande quand une carte s'affiche : l'IGN voit donc la zone affichée, autour du bien quand vous ouvrez sa fiche.

## Ce que Scout consomme

Chercher ne consomme rien : c'est votre ordinateur qui ouvre les sites. Seul ce que Scout demande à Claude compte dans votre abonnement : lire une annonce, la résumer, la comparer à une autre qui lui ressemble, comprendre la recherche que vous écrivez en une phrase, ou lire une alerte ou une annonce envoyée que Scout ne sait pas lire seul. Des annonces que Scout trouve sur les sites, Claude ne lit que celles qui peuvent vous convenir. Il n'y revient que si leur page change ou si vous changez vos souhaits.

Mesuré le 24 décembre 2026 sur de vraies annonces, avec un abonnement Max : 96 annonces lues et 85 biens résumés en onze minutes, pour moins d'un point de la limite de 5 heures. Un abonnement Pro a une limite plus basse : la même lecture y prend une plus grande part. Les souhaits libres comptent aussi : avec vingt, le maximum, Claude écrit presque deux fois plus pour les mêmes annonces.

Les premiers jours sont les plus chargés, car Claude lit ce qui est déjà en ligne. Une recherche très large peut aussi lui donner des centaines d'annonces par jour. Votre abonnement a deux limites : l'une repart à zéro toutes les 5 heures, l'autre chaque semaine. Scout s'arrête à 80 % de l'une ou de l'autre, et reprend après sa remise à zéro. Ces deux pourcentages se règlent dans la page « État », de 10 à 95 % : plus bas, il vous en reste plus ; plus haut, Scout travaille plus longtemps. La page « État » dit ce qu'il a demandé à Claude depuis sept jours.

## Les commandes de Scout

Elles se tapent dans [un terminal](#ouvrir-un-terminal), la fenêtre où l'on écrit des commandes.

| Commande | Effet |
|---|---|
| `scout start` | Lance Scout et ouvre votre tableau de bord. S'il tourne déjà, ouvre seulement le tableau de bord |
| `scout stop` | Arrête Scout |
| `scout status` | Dit si Scout marche, où en est votre consommation Claude et ce qu'il reste à régler |
| `scout login` | Ouvre la connexion officielle à Claude. Le compte choisi devient aussi celui de Claude Code sur cet ordinateur |
| `scout autostart on` ou `off` | Démarre Scout avec l'ordinateur, ou plus. La page « État » le fait aussi. Sans `on` ni `off`, dit ce qu'il en est |
| `scout demo` | Montre Scout sur des annonces inventées |

`scout start` lance deux programmes : celui qui cherche et celui qui affiche. Si l'un tombe en panne, il est relancé tout seul. Pour en suivre un dans une fenêtre, arrêtez Scout, puis tapez `scout run` (la recherche) ou `scout dashboard` (le tableau de bord) : il s'arrête avec `Ctrl` + `C`.

Le seuil d'arrêt et le rythme des passages se règlent, si besoin, dans un fichier `scout.yaml` à placer dans le dossier de vos données ([réglages possibles](architecture.md#réglages-techniques)). Scout le lit à son lancement.

## Ouvrir un terminal

- macOS : `Cmd` + `Espace`, tapez « Terminal », puis `Entrée`.
- Windows : `Windows` + `X`, puis « Terminal » ou « Windows PowerShell ».
- Linux : `Ctrl` + `Alt` + `T` sur la plupart des systèmes.

Écrivez la commande, puis appuyez sur `Entrée`.

## Mettre à jour

Écrivez à Claude Code :

> Mets à jour Scout depuis https://github.com/G-RELIQUET/Scout.

Scout s'arrête le temps de la mise à jour, puis repart. Vos données sont conservées. Si la mise à jour échoue, votre version d'avant marche toujours : si Scout est resté arrêté, tapez `scout start`.

Une fois par jour, dès que vous avez une recherche, Scout demande à GitHub, le site qui le distribue, si une version plus récente est publiée. GitHub voit alors l'adresse Internet de votre ordinateur, rien d'autre sur vous. La page « État » vous prévient, et rien ne s'installe tout seul. Pour couper cette vérification : même page, « Me signaler les nouvelles versions ».

## Désinstaller

Écrivez à Claude Code :

> Désinstalle Scout en suivant https://github.com/G-RELIQUET/Scout.

Il vous demandera séparément s'il faut effacer vos données, puis retirer `uv`. Vous pouvez aussi [tout enlever à la main](#tout-enlever-à-la-main).

Si vous avez branché une boîte aux alertes, commencez par le tableau de bord : page « Sources », « Ne plus lire cette boîte ». Son mot de passe est alors effacé du trousseau de l'ordinateur.

## Quand ça bloque

| Ce que vous voyez | Que faire |
|---|---|
| `command not found`, ou « scout » n'est pas reconnu | Fermez toutes les fenêtres de terminal et rouvrez-en une. Si rien ne change, tapez `uv tool update-shell` et recommencez |
| Scout ne trouve pas Claude | Il lui manque la commande `claude`. Installez-la avec le [guide officiel](https://code.claude.com/docs/fr/terminal-guide), puis tapez `scout login`. Si elle marche déjà dans un terminal, tapez-y seulement `scout status` : Scout retient où elle est |
| Scout dit que personne n'est connecté | Tapez `scout login` et connectez-vous dans la page qui s'ouvre. Si elle affiche un code, collez-le dans le terminal et nulle part ailleurs |
| Scout ne voit pas d'abonnement | Vous êtes peut-être connecté avec un autre compte : tapez `scout login` et choisissez celui qui a l'abonnement |
| Scout n'arrive pas à lire votre consommation | Vérifiez votre connexion Internet. Si le message reste, tapez `claude update`, puis `scout login`. En attendant, Scout n'utilise pas Claude |
| Les pages sont noires, ou blanches | Scout prend l'affichage de votre ordinateur. Pour en changer, cliquez sur le soleil ou la lune, en haut à droite |
| Scout est en pause à cause de votre abonnement | C'est voulu, pour vous laisser de quoi travailler ([ce que Scout consomme](#ce-que-scout-consomme)). Il reprend seul après la remise à zéro. Pour qu'il reprenne plus tôt, relevez son pourcentage dans « État », « Quand Scout s'arrête » |
| Scout dit qu'il tourne déjà | Il a été lancé par `scout start`, ou dans une autre fenêtre. `scout stop` l'arrête, ou vous dit de fermer cette fenêtre |
| Le navigateur demande d'ouvrir Scout depuis le terminal | Tapez `scout start`. Lui seul donne à votre navigateur la clé du tableau de bord |
| Le tableau de bord s'affiche mal ou sans couleurs | Mettez votre navigateur à jour. Il faut Chrome ou Edge 123, Firefox 121, Safari 17.5, ou une version plus récente |
| Le tableau de bord ne répond plus | Tapez `scout stop`, puis `scout start` |
| Des annonces n'ont pas leur phrase de résumé | Claude ne les a peut-être pas encore lues : la page « État » dit s'il est en train de lire, et ce qui l'en empêche. Sinon, l'annonce n'a pas de description, Claude n'y est pas arrivé après trois essais, ou Scout a refusé sa phrase, par exemple pour un contact ou un chiffre qui n'est pas dans l'annonce |
| Aucune annonce n'arrive | Regardez la page « État ». Scout est arrêté : tapez `scout start`. Sinon, votre recherche est peut-être trop stricte : l'onglet « Écartées par Scout » dit quel critère écarte le plus |
| Un site a refusé Scout | Scout n'insiste pas. Il réessaie le lendemain, puis une fois par semaine. Les autres sites continuent |
| Rien n'arrive de Leboncoin ou de SeLoger | La page « Sources » dit combien d'alertes sont arrivées de chaque site. Aucune : regardez les indésirables de la boîte, puis vérifiez que l'alerte est créée avec la bonne adresse ([guide](guides/alertes.md)) |
| Votre boîte aux alertes refuse Scout | Lisez ce que dit la page « Sources ». Le plus souvent, il lui faut un mot de passe fait pour lui, pas celui de votre compte ([guide](guides/alertes.md)). Parfois, c'est un réglage à activer dans votre messagerie. Scout n'essaie plus tant que vous n'avez pas saisi de nouveau le mot de passe : une messagerie se bloque après trop d'essais |
| L'extension dit que Scout ne répond pas | Votre tableau de bord est fermé. Tapez `scout start`, puis cliquez de nouveau ([guide](guides/extension.md)) |
| Scout ne donne plus de nouvelles | S'il vient de démarrer, attendez une minute. Sinon, tapez `scout stop`, puis `scout start` |
| Scout dit que son dossier a été déplacé | Remettez ce dossier à sa place, puis tapez `scout start`. Sans lui, Scout repart de zéro |
| Un changement dans `scout.yaml` reste sans effet | Tapez `scout stop`, puis `scout start` |
| Un téléchargement échoue | Vérifiez votre connexion et réessayez. Le réseau d'une entreprise peut bloquer ces adresses : essayez ailleurs ou demandez au service informatique |

Pour tout le reste, écrivez à Claude Code : « Scout ne marche pas. Répare-le en suivant https://github.com/G-RELIQUET/Scout. »

Vous pouvez aussi ouvrir un [ticket](https://github.com/G-RELIQUET/Scout/issues). Il est public : n'y mettez ni votre recherche, ni une vraie annonce, ni des coordonnées.

## Installer à la main

1. **[Ouvrez un terminal](#ouvrir-un-terminal).**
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
4. **Installez Scout.** La ligne est la même partout, et prend toujours la dernière version publiée :

   ```sh
   uv tool install --reinstall --managed-python --python 3.13 "scout-immo @ https://github.com/G-RELIQUET/Scout/releases/latest/download/scout.zip"
   ```

   Ne tapez pas `pip install scout` : ce nom appartient à un autre projet.
5. **Vérifiez.**

   ```sh
   scout status
   ```

   S'il reste quelque chose à régler, Scout le dit. Voir [Quand ça bloque](#quand-ça-bloque).

Pour mettre à jour, tapez `scout stop`, puis de nouveau la ligne de l'étape 4, puis `scout start`. Tapez cette dernière commande même si la ligne de l'étape 4 a échoué : votre version d'avant est toujours là.

## Tout enlever à la main

1. **Vos branchements**, si vous en avez fait. Dans le tableau de bord :
   - page « Sources », « Ne plus lire cette boîte » : le mot de passe de la boîte aux alertes est effacé du trousseau. Retirez-le aussi [chez Google](https://myaccount.google.com/apppasswords), ou dans votre messagerie ;
   - page « Ajouter une annonce », « Délier » à côté de chaque navigateur, puis retirez l'extension de ce navigateur ([comment faire](guides/extension.md#la-retirer)).

   Scout est déjà parti ? Cherchez « Scout » dans le trousseau de l'ordinateur : « Trousseaux d'accès » sur macOS, « Gestionnaire d'identification » sur Windows, « Mots de passe et clés » sur Linux.
2. **Scout.** Dans un terminal, tapez ces trois lignes, une à la fois. La deuxième dit à l'ordinateur de ne plus chercher Scout à chaque démarrage :

   ```sh
   scout stop
   scout autostart off
   uv tool uninstall scout-immo
   ```

3. **Vos données.** Mettez à la corbeille le dossier indiqué [plus haut](#ce-qui-est-installé-et-où). Pour le trouver, collez son adresse, sans le dernier mot, dans le Finder (menu Aller, « Aller au dossier… »), ou dans la barre d'adresse de l'Explorateur sur Windows et du gestionnaire de fichiers sur Linux.
4. **`uv` et sa copie de Python**, si vous ne vous en servez pas pour autre chose. `uv tool list` doit répondre `No tools installed`.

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

5. **Les dernières traces.** Sur macOS et Linux, supprimez les dossiers `~/.config/uv`, `~/.cache/uv` et `~/.local/share/uv`. Sur Windows, `%LOCALAPPDATA%\uv` et `%APPDATA%\uv`.

   Il reste la ligne que `uv` a ajoutée aux réglages du terminal : `. "$HOME/.local/bin/env"`, dans `~/.zshrc`, `~/.profile` ou un fichier voisin. Gardez-la si `~/.local/bin` contient encore un programme, `claude` par exemple, car elle sert aussi à le trouver. Sinon, retirez-la, puis supprimez les fichiers `env` et `env.fish` de ce dossier, et `~/.config/fish/conf.d/uv.env.fish`. Sur Windows, la même précaution vaut pour l'entrée `.local\bin` de la variable `Path`.

La commande `claude` s'enlève avec son [guide officiel](https://code.claude.com/docs/fr/setup#uninstall-claude-code).
