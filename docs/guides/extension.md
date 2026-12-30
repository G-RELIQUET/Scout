# Envoyer une annonce à Scout en un clic

Vous regardez une annonce sur Leboncoin, SeLoger, PAP, Bien'ici ou le site d'une agence. Un clic sur l'icône de Scout l'envoie à votre tableau de bord, la page où Scout montre vos annonces. Il la lit, la compare à votre recherche et la garde avec les autres.

C'est le rôle de l'extension de Scout, un petit programme que l'on ajoute à son navigateur. Elle marche avec Chrome, Edge, Brave et Opera, dans une version récente. Elle n'existe pas encore pour Firefox ni pour Safari.

## Sans rien installer

Le copier-coller marche avec tous les navigateurs :

1. Devant l'annonce d'un seul bien, sélectionnez son texte, description comprise, et copiez-le.
2. Dans Scout, ouvrez « Nouveautés ». En haut à droite, cliquez sur « Ajouter une annonce ».
3. Collez le texte. Si vous collez aussi l'adresse de la page, Scout pourra la rouvrir pour vous.
4. Cliquez sur « Envoyer à Scout ».

## L'installer

Elle n'est pas encore dans la boutique des navigateurs : c'est prévu. D'ici là, elle s'ajoute à la main, une fois pour chaque navigateur. La page « Ajouter une annonce » montre les mêmes étapes.

![La page « Ajouter une annonce » du tableau de bord : à gauche, de quoi coller une annonce ; à droite, le bouton « Télécharger l'extension » et les étapes de son installation](../images/ajouter.png)

Les mots entre guillemets sont ceux de Chrome ; les autres navigateurs disent à peu près la même chose.

1. Dans Scout, ouvrez « Nouveautés ». En haut à droite, cliquez sur « Ajouter une annonce », puis sur « Télécharger l'extension ». Vous recevez un fichier, `extension-scout.zip`.
2. Ouvrez ce fichier : il en sort un dossier, `extension-scout`. Rangez-le là où il restera, par exemple dans vos documents, car votre navigateur en a besoin à chaque démarrage. Sous Windows, « Extraire tout » peut le mettre dans un autre dossier du même nom : gardez celui où se trouvent les fichiers.
3. Dans un nouvel onglet, écrivez `chrome://extensions` à la place de l'adresse, puis appuyez sur Entrée.
4. En haut à droite, activez « Mode développeur », et laissez-le activé. Sans lui, votre navigateur dit cette extension « potentiellement dangereuse », puis la retire à son prochain démarrage : il le fait pour toutes celles qui ne viennent pas de sa boutique.
5. Cliquez sur « Charger l'extension non empaquetée », puis choisissez le dossier `extension-scout`.
6. Revenez sur la page « Ajouter une annonce » et cliquez sur l'icône de Scout : pas la maison en haut de la page, mais celle qui vient d'arriver à droite de la barre d'adresse. Une petite fenêtre répond « C'est relié ». Si vous ne voyez pas l'icône, cliquez sur la pièce de puzzle, puis sur l'épingle à côté de Scout.

![La page des extensions de Chrome, une fois Scout ajouté : en haut à droite, « Mode développeur » activé ; en haut à gauche, « Charger l'extension non empaquetée » ; au milieu, Scout, avec les boutons « Détails » et « Supprimer »](../images/extensions-chrome.png)

C'est fait pour de bon : l'extension s'en souvient. La page « Ajouter une annonce » montre les navigateurs reliés, cinq au plus. Le bouton « Délier » retire à l'un d'eux le droit d'envoyer des annonces.

Votre navigateur se méfie des extensions ajoutées ainsi, et il a raison : n'en ajoutez une que si vous savez d'où elle vient. Celle-ci est livrée avec Scout, et [son code](https://github.com/G-RELIQUET/Scout/tree/main/scout/extension) est public.

## Envoyer une annonce

1. Ouvrez la page d'un seul bien, pas une liste de résultats, et attendez qu'elle s'affiche.
2. Cliquez sur l'icône de Scout, à droite de la barre d'adresse. La petite fenêtre répond « C'est envoyé ».

![Les deux réponses de la petite fenêtre de Scout. « C'est relié » : quand une annonce vous intéresse sur un site, cliquez sur l'icône de Scout, il la reçoit aussitôt. « C'est envoyé » : annonce reçue, Scout la lit : une minute environ](../images/extension.png)

Vous pouvez alors fermer la page. Si Scout est en marche, il lit l'annonce : comptez une minute environ. Pour savoir ce qu'elle est devenue, regardez « Derniers envois », dans la page « Ajouter une annonce ».

Le prix a baissé, la description a changé ? Envoyez la page de nouveau : Scout met à jour l'annonce qu'il a déjà.

## Ce que l'extension voit, et ce qu'elle ne voit pas

- **Rien sans votre clic.** Elle ne demande aucun accès permanent aux sites que vous visitez.
- **Une seule page, celle que vous regardez.** Ni vos autres onglets, ni votre historique. Elle n'ouvre aucune page, n'en recharge aucune et n'y change rien.
- **Pas ce qui vous concerne.** Elle laisse de côté ce que vous avez tapé dans un formulaire et le code de la page, où un site range parfois les informations de votre compte. Si votre nom est écrit sur la page, en haut par exemple, il part avec le reste. Scout n'en garde que l'annonce.
- **Elle n'envoie la page qu'à Scout, sur votre ordinateur.** Il en efface d'abord les numéros de téléphone et les adresses e-mail. Quand il n'arrive pas à la lire seul, ce qui est fréquent, il en confie le texte à Claude, avec votre abonnement. Il peut aussi lui donner la description d'un bien qui vous intéresse, comme pour toute annonce. Une fois l'annonce lue, il efface la page.
- **Pas vos autres pages, même par erreur.** Une page qui n'a pas l'air d'une annonce, comme celle d'une banque, n'est confiée à personne. Celle d'une boîte e-mail est refusée.
- **Pas tous les sites.** Quelques réseaux d'agences interdisent dans leurs conditions de copier leurs annonces, comme Laforêt et Guy Hoquet ([la liste](../sources.md#en-attente-dun-accord)). Scout refuse alors la page et n'en garde rien.

Tout est écrit en détail dans [sa page de confidentialité](../confidentialite-extension.md).

## La mettre à jour

Après une mise à jour de Scout, téléchargez l'extension de nouveau : dans la page « Ajouter une annonce », le bouton est sous « Relier un autre navigateur ». Remplacez l'ancien dossier `extension-scout` par le nouveau, au même endroit. Dans `chrome://extensions`, cliquez ensuite sur la flèche ronde, sous Scout. Votre navigateur reste relié.

## La retirer

1. Dans la page « Ajouter une annonce », cliquez sur « Délier », à côté du nom de ce navigateur.
2. Dans `chrome://extensions`, cliquez sur « Supprimer », sous Scout. Si vous n'avez pas d'autre extension ajoutée à la main, désactivez aussi « Mode développeur ».
3. Effacez le dossier `extension-scout`.

Les annonces déjà envoyées restent dans Scout.

## Quand ça ne marche pas

| Ce que vous voyez | Que faire |
|---|---|
| L'icône de Scout n'est pas là | Cliquez sur la pièce de puzzle, à droite de la barre d'adresse : elle y est peut-être rangée. Sinon, le dossier `extension-scout` a été déplacé ou effacé, ou le mode développeur a été coupé : installez l'extension de nouveau, puis reliez-la |
| Votre navigateur dit Scout « potentiellement dangereuse » | Le mode développeur est coupé : activez-le, l'avertissement disparaît |
| Votre navigateur répond « Fichier manifeste absent ou illisible » | Vous avez choisi un autre dossier. Prenez celui où se trouve le fichier `manifest.json` |
| « Reliez d'abord Scout » | Ouvrez votre tableau de bord et, sur cette page, cliquez de nouveau sur l'icône à droite de la barre d'adresse |
| « À relier de nouveau » | Ce navigateur a été délié, ou un sixième a pris sa place. Même geste : l'icône, sur la page du tableau de bord |
| « Scout ne répond pas » | Votre tableau de bord est fermé. [Ouvrez un terminal](../installation.md#ouvrir-un-terminal), tapez `scout start`, puis appuyez sur Entrée. Dans la page qui s'ouvre, cliquez sur l'icône à droite de la barre d'adresse |
| « Rien à envoyer ici » | Ce n'est pas la page d'une annonce, c'est un document PDF, ou la page n'est pas encore affichée. Attendez un peu, puis recommencez |
| « Adresse trop longue » | Copiez le texte de l'annonce, puis collez-le dans la page « Ajouter une annonce » |
| « Pas sur ce site » | Ses conditions interdisent de copier ses annonces. Il n'y a rien à réparer |
| « C'est envoyé », mais l'annonce n'arrive pas | La page « Ajouter une annonce » dit pourquoi, sous « Derniers envois ». Si Scout est arrêté, tapez `scout start` dans [un terminal](../installation.md#ouvrir-un-terminal) |

Autre chose ? Voyez [Quand ça bloque](../installation.md#quand-ça-bloque).
