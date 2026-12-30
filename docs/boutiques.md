# Publier l'extension dans les boutiques

Pour les mainteneurs. Tout ce qu'il faut copier dans le Chrome Web Store et dans le catalogue de Firefox (addons.mozilla.org) pour y proposer l'extension de Scout. Règles des deux boutiques lues le 29 décembre 2026.

Edge, Brave et Opera installent les extensions du Chrome Web Store : deux dossiers suffisent. Safari demande un compte développeur payant chez Apple : on y copie et colle l'annonce.

## Avant de commencer

- **Une version publiée de Scout.** Les paquets se font depuis elle, jamais depuis un travail en cours ([comment la publier](../CONTRIBUTING.md#publier-une-version)).
- **Une adresse e-mail réservée à cela.** Les boutiques affichent le nom et l'adresse de qui publie. N'y mettez pas votre adresse personnelle.
- **La validation en deux étapes**, sur les deux comptes. Le Chrome Web Store l'exige du compte Google. Firefox l'exige du compte Mozilla : [une application de codes](https://blog.mozilla.org/addons/2021/03/11/two-factor-authentication-required-for-extension-developers/) ou [une clé d'accès](https://support.mozilla.org/en-US/kb/use-passkey-mozilla-account). Gardez les codes de secours de Mozilla : sans eux, un téléphone perdu ferme pour toujours le compte et l'extension.
- **Des frais d'inscription chez Chrome**, à payer une seule fois. Le montant s'affiche à l'inscription. Aucuns frais ne sont annoncés chez Firefox.

## Faire les paquets

Dans le dossier du projet, sur l'étiquette de la version publiée :

```sh
python tools/pack_extension.py paquets
```

Deux fichiers arrivent dans `paquets/` : `scout-chrome-<version>.zip` et `scout-firefox-<version>.zip`. Le code est le même dans les deux. Seul le manifeste change : Firefox veut un identifiant et la liste des données transmises.

L'identifiant de Firefox, `@scout-immo.g-reliquet`, est définitif dès le premier envoi. Le changer ferait une autre extension.

## Les textes communs

**Nom**

> Scout, annonces immobilières

**Résumé** (132 caractères au plus chez Chrome, qui le lit dans le manifeste)

> Un clic envoie à Scout, sur votre ordinateur, l'annonce que vous regardez. Rien d'autre.

**Description**

> Vous cherchez une maison ou un appartement à acheter ? Scout relève les annonces, les compare à vos critères et vous montre celles qui valent le coup, dans un tableau de bord sur votre ordinateur.
>
> Certains sites ne peuvent pas être lus par un programme. Cette extension comble ce manque : devant une annonce qui vous plaît, cliquez sur l'icône de Scout. L'annonce rejoint les autres, avec sa note et ses points à vérifier.
>
> CE QU'ELLE FAIT
> • Un clic : la page affichée part vers Scout, sur votre ordinateur.
> • Le prix a baissé ? Un nouveau clic met l'annonce à jour.
>
> CE QU'ELLE NE FAIT PAS
> • Rien sans votre clic. Elle n'a aucun accès permanent aux sites que vous visitez.
> • Elle ne lit ni vos autres onglets, ni votre historique, ni ce que vous tapez.
> • Pas de publicité, pas de statistiques, pas de compte à créer.
>
> CE QU'IL VOUS FAUT
> Scout, installé sur votre ordinateur : l'extension seule ne sert à rien. Il est gratuit et son code est public. Il se sert de votre abonnement Claude pour lire les annonces. Installation : https://github.com/G-RELIQUET/Scout
>
> Scout est un projet indépendant, sans lien avec Anthropic ni avec les sites d'annonces.

**Images**, dans [docs/images/boutiques/](images/boutiques/). Annonces et photos y sont inventées.

| Fichier | Pour |
|---|---|
| `icone-128.png` | L'icône de la boutique |
| `capture-1.png`, `capture-2.png`, `capture-3.png` (1280 × 800) | Les captures d'écran, dans cet ordre |
| `vignette-440x280.png` | La petite image promotionnelle de Chrome |

**Adresses**

| Champ | Adresse |
|---|---|
| Site | `https://github.com/G-RELIQUET/Scout` |
| Assistance | `https://github.com/G-RELIQUET/Scout/issues` |
| Règles de confidentialité | `https://github.com/G-RELIQUET/Scout/blob/main/docs/confidentialite-extension.md` |

## Chrome Web Store

Sur le [tableau de bord des développeurs](https://chrome.google.com/webstore/devconsole), « Nouvel élément », puis `scout-chrome-<version>.zip`. Les noms des boutons peuvent varier un peu.

### Fiche

Langue : français. Catégorie : « Outils ». Textes, images et adresses ci-dessus.

### Confidentialité

**Objectif unique**

> Envoyer à Scout, le programme installé sur l'ordinateur de l'utilisateur, l'annonce immobilière affichée dans l'onglet actif, quand il clique sur l'icône.

**Justification de chaque autorisation**

| Autorisation | Pourquoi |
|---|---|
| `activeTab` | Lire la page affichée au moment où l'utilisateur clique sur l'icône, et elle seule. L'extension n'a ainsi aucun accès permanent aux sites. |
| `scripting` | Copier le texte et la mise en page de l'annonce affichée, après le clic. Le script exécuté fait partie du paquet. |
| `storage` | Garder l'adresse locale de Scout et le jeton qui permet de lui envoyer une page, pour ne relier le navigateur qu'une fois. |
| `http://127.0.0.1/*` | Envoyer la page à Scout, qui tourne sur le même ordinateur. C'est la seule adresse que l'extension contacte. |

**Code distant** : « Non, je n'utilise pas de code distant ».

**Données collectées.** Rien n'arrive à l'auteur, mais la boutique compte aussi ce qui est transmis à un autre programme. Cochez donc :

- « Contenu du site Web » : le texte de l'annonce ;
- « Historique Web » : l'adresse et le titre de la page envoyée.

La page peut aussi porter un nom, celui du vendeur ou du conseiller. L'extension ne le cherche pas : c'est du contenu de site, déjà coché. Laissez le reste décoché, puis cochez les trois engagements : pas de vente, pas d'usage sans rapport avec l'objectif, rien pour décider d'un crédit. Ils sont tenus.

### Distribution

Gratuit, public. Pays : la France suffit, Scout ne cherche que là.

La boutique demande si vous êtes un « professionnel » au sens du droit européen. C'est à qui publie de répondre, pour lui-même.

### Instructions de test

À coller telles quelles, en anglais :

> The extension only works with Scout, a free and open-source program that runs on the user's own computer (macOS, Windows or Linux). No account is needed. Everything is in French.
>
> 1. Install uv (https://docs.astral.sh/uv/), then run:
> uv tool install --managed-python --python 3.13 "scout-immo @ https://github.com/G-RELIQUET/Scout/releases/latest/download/scout.zip"
> 2. Run: scout start
> The dashboard opens in the default browser, on http://127.0.0.1:5757. If the extension is in another browser, make that one the default browser and run "scout start" again: the page opens there.
> 3. On that dashboard page, click the icon of the extension. It answers "C'est relié" (paired).
> 4. Open the page of one home for sale in France, on the website of any real-estate agency, and click the icon again. It answers "C'est envoyé" (sent).
> 5. On the dashboard, open http://127.0.0.1:5757/ajouter. Under "Derniers envois", the page that was sent is listed with what became of it.
>
> Claude, the AI assistant that Scout can use, is not needed for this test. Without it, a page that Scout cannot read by itself keeps the words "Claude doit encore la lire" (still to be read by Claude), which is expected.
> "scout demo" shows a dashboard full of invented listings. The extension cannot be paired with it, on purpose, because it is erased at the end.
> To remove Scout: scout stop, then scout autostart off, then uv tool uninstall scout-immo. Its data stays in the folder that "scout status" names under "Données"; delete it by hand.

## Firefox

Sur [addons.mozilla.org](https://addons.mozilla.org/developers/), « Soumettre un nouveau module », distribution « Sur ce site », puis `scout-firefox-<version>.zip`.

- **Compatibilité** : Firefox pour ordinateur seulement. Décochez Android, où Scout n'existe pas. Le contrôle automatique donne un avertissement à ce sujet, sans gravité.
- **Code source** : répondez « Non » à la question sur les outils de compression. Le code du paquet est celui du dépôt, sans changement ; seul le manifeste est écrit par `tools/pack_extension.py`.
- **Catégorie** : la plus proche est « Shopping ».
- **Licence** : GNU Affero General Public License 3.0, celle de Scout. Si elle manque dans la liste, choisissez « Autre » et donnez l'adresse du fichier [LICENSE](../LICENSE).
- **Règles de confidentialité** : collez le texte de [cette page](confidentialite-extension.md).
- **Notes pour l'examinateur** : les instructions de test ci-dessus, puis ceci :

> The extension declares "websiteContent" and "browsingActivity" because the page on the screen, its address and its title are sent to Scout, outside the browser. They go to 127.0.0.1 only, after a click. Before each transfer, the local server must prove with an HMAC that it holds the token given when the browser was paired.
> No code is minified, bundled or generated. Only manifest.json differs from the repository: tools/pack_extension.py adds what Firefox asks for. Source: https://github.com/G-RELIQUET/Scout/tree/main/scout/extension

À l'installation, Firefox montre lui-même ces deux données et demande l'accord de l'utilisateur. Il faut Firefox 140 ou plus récent.

## Une fois acceptée

1. Installez l'extension depuis chaque boutique, reliez-la à Scout et envoyez une annonce.
2. Changez ce qui dit encore de l'ajouter à la main : la page « Ajouter une annonce », « Premiers pas » et le [guide de l'extension](guides/extension.md).
3. À chaque version de Scout qui change `scout/extension/`, refaites les paquets et envoyez-les sur la même fiche. Si l'extension n'a pas changé, il n'y a rien à faire.
4. Une autorisation, une donnée ou une adresse de plus ? Mettez à jour cette page et la page de confidentialité dans la même modification. `tests/test_pack_extension.py` vérifie que chaque autorisation est expliquée ici.
