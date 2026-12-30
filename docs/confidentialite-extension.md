# Confidentialité de l'extension Scout

*[English version below](#privacy-of-the-scout-extension).* En vigueur depuis le 29 décembre 2026.

L'extension Scout a un seul rôle : quand vous cliquez sur son icône, elle envoie l'annonce immobilière affichée à Scout, le programme installé sur votre ordinateur. Ni l'extension ni Scout n'ont de serveur : l'auteur de Scout ne reçoit rien, ni vos pages, ni statistiques.

## Ce qu'elle lit

Rien sans votre clic. À ce moment-là, et dans l'onglet affiché seulement, elle copie :

- l'adresse et le titre de la page ;
- son texte et sa mise en page, avec les données que le site écrit pour les moteurs de recherche.

Elle laisse de côté les autres scripts de la page, ses champs et ce que vous y avez tapé. Elle ne lit ni vos autres onglets, ni votre historique, ni vos mots de passe. Si votre nom est écrit sur la page, il part avec elle.

## Où cela va

L'extension ne l'envoie qu'à Scout, sur votre ordinateur (adresse `127.0.0.1`). Avant chaque envoi, elle vérifie que c'est bien votre Scout qui répond.

Scout refuse les boîtes e-mail qu'il connaît (Gmail, Outlook…) et les sites qui interdisent la copie de leurs annonces. Il efface les numéros de téléphone et les adresses e-mail qu'il reconnaît, puis lit la page et n'en garde que l'annonce.

## Ce qui peut ensuite quitter votre ordinateur

C'est Scout qui le fait, pas l'extension, et il traite cette annonce comme toutes les autres :

- **Le texte de l'annonce va à Claude**, l'assistant d'Anthropic, avec votre propre abonnement. Scout s'en sert pour lire une page qu'il ne comprend pas seul, tirer les informations de la description, comparer le bien à vos souhaits et repérer les doublons. Il ne lui donne pas une page qui ne ressemble pas à une annonce. Les [règles d'Anthropic](https://www.anthropic.com/legal/privacy) s'appliquent alors.
- **Les photos** s'affichent depuis le site de l'annonce, qui voit donc votre adresse IP, comme lors d'une visite.
- **Trois services publics** reçoivent de quoi compléter la fiche du bien, jamais la page : sa position approximative pour les risques (Géorisques), sa commune pour les prix de vente (data.gouv.fr), la zone affichée pour la carte (IGN).

## Ce qui est gardé

| Où | Quoi | Combien de temps |
|---|---|---|
| Dans votre navigateur | L'adresse locale de Scout, un jeton qui permet d'envoyer des pages, un numéro tiré au hasard | Jusqu'à ce que vous retiriez l'extension |
| Dans votre navigateur | L'empreinte du dernier envoi, pour ne pas l'envoyer deux fois. On ne peut pas en retrouver la page | Jusqu'à la fermeture du navigateur |
| Dans Scout | Le contenu de la page | Jusqu'à ce que Scout l'ait lue ou refusée |
| Dans Scout | La ligne de l'envoi : titre, adresse, résultat | 30 jours après la lecture |
| Dans Scout | L'annonce : son adresse, son titre, son texte, ses photos (leur adresse seulement) et ce que Scout y a lu | Jusqu'à ce que vous effaciez les données de Scout |
| Dans Scout | Le navigateur relié : son nom (« Chrome sur Mac »), son numéro, l'empreinte de son jeton, la date du dernier envoi | Jusqu'à ce que vous le déliiez |

## Ce que nous ne faisons pas

Ces données ne sont ni vendues, ni louées, ni utilisées pour de la publicité, pour établir un profil ou pour décider d'un crédit. L'auteur de Scout ne les voit jamais. L'usage qui en est fait respecte les règles du Chrome Web Store sur les données des utilisateurs, exigences d'utilisation limitée comprises.

## Tout arrêter

Dans Scout, « Ajouter une annonce », puis « Délier » : ce navigateur ne peut plus rien envoyer. Retirer l'extension de votre navigateur efface ce qu'elle y gardait. Pour effacer aussi ce que Scout garde, suivez [« Désinstaller »](installation.md#désinstaller).

## Vérifier, poser une question

Le [code de l'extension](../scout/extension/) est public et n'est pas compressé. Une question ? [Ouvrez un ticket](https://github.com/G-RELIQUET/Scout/issues), sans y écrire d'information personnelle. Si cette page change, son [historique](https://github.com/G-RELIQUET/Scout/commits/main/docs/confidentialite-extension.md) dit quand et comment.

---

# Privacy of the Scout extension

In force since 29 December 2026.

The Scout extension has a single purpose: when you click its icon, it sends the real-estate listing on the screen to Scout, the program installed on your own computer. Neither the extension nor Scout has a server: the author of Scout receives nothing, neither your pages nor any statistics.

**What it reads.** Nothing without your click. At that moment, and in the active tab only, it copies the address and the title of the page, its text and markup, and the structured data that the site writes for search engines. It leaves out the other scripts, the form fields and anything you typed. It reads neither your other tabs, nor your history, nor your passwords. If your name is written on the page, it goes with it.

**Where it goes.** The extension sends it to Scout only, on your computer (`127.0.0.1`). Before each transfer, it checks that your own Scout is the one that answers. Scout refuses the mailboxes it knows (Gmail, Outlook…) and the sites whose terms forbid copying their listings. It erases the phone numbers and e-mail addresses it recognises, then reads the page and keeps only the listing.

**What may then leave your computer.** Scout does this, not the extension, and it treats this listing like any other:

- the text of the listing goes to Claude, Anthropic's assistant, through your own subscription: to read a page that Scout does not understand by itself, to draw facts from the description, to compare the home with your wishes and to spot duplicates. A page that does not look like a listing is not given to it. [Anthropic's privacy policy](https://www.anthropic.com/legal/privacy) then applies;
- photos are displayed from the website of the listing, which therefore sees your IP address, as when you visit it;
- three French public services receive what completes the home's file, never the page: its approximate position for natural risks (Géorisques), its town for past sale prices (data.gouv.fr), the area on display for the map (IGN).

**What is kept.** In your browser: the local address of Scout, a token that allows sending pages and a random number, until you remove the extension; a fingerprint of the last page sent, until the browser is closed. In Scout: the content of the page until it has been read or refused; the title, address and outcome of each transfer for 30 days after it was read; the listing (address, title, text, addresses of its photos, and what Scout read there) until you erase the data of Scout; the paired browser (its name, its number, a fingerprint of its token, the date of the last transfer) until you unpair it.

**What we never do.** This data is not sold, rented or used for advertising, profiling or creditworthiness. The author of Scout never sees it. The use of the information received by this extension adheres to the Chrome Web Store User Data Policy, including the Limited Use requirements.

**How to stop.** In Scout, open « Ajouter une annonce » and click « Délier »: this browser can no longer send anything. Removing the extension erases what it kept. To erase what Scout keeps too, follow [« Désinstaller »](installation.md#désinstaller).

**Questions.** The [source code](../scout/extension/) is public and not minified. [Open an issue](https://github.com/G-RELIQUET/Scout/issues), without any personal information in it. The [history of this page](https://github.com/G-RELIQUET/Scout/commits/main/docs/confidentialite-extension.md) shows every change.
