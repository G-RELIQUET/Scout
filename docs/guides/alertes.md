# Recevoir les annonces de Leboncoin, SeLoger, PAP et Bien'ici

Ces sites interdisent les robots : Scout ne peut pas s'y connecter ni y chercher à votre place, et n'ouvre jamais leurs pages. Mais ils écrivent à ceux qui le demandent quand une annonce correspond à leur recherche. Scout lit ces e-mails, les « alertes », et ajoute leurs annonces aux autres.

Il lui faut une boîte mail à part. Quatre étapes, à faire une seule fois, votre téléphone à portée de main :

1. [Créer une adresse pour vos alertes](#1-créer-une-adresse-pour-vos-alertes)
2. [Préparer un mot de passe pour Scout](#2-préparer-un-mot-de-passe-pour-scout)
3. [Les donner à Scout](#3-les-donner-à-scout)
4. [Créer une alerte sur chaque site](#4-créer-une-alerte-sur-chaque-site)

La page « Sources » de Scout montre les mêmes étapes. Si vous vous perdez chez Google, décrivez à Claude ce que vous voyez, sans jamais lui donner de mot de passe. Et si vous préférez ne rien brancher, vous pouvez [ajouter des annonces vous-même](#ajouter-une-annonce-vous-même).

![La section « Grands sites » de la page « Sources ». Ses quatre étapes : créer une adresse, préparer un mot de passe avec les deux liens vers Google, donner l'adresse et le mot de passe à Scout, créer une alerte sur chaque site](../images/alertes-etapes.png)

## Pourquoi une boîte à part

Un mot de passe de messagerie ouvre toute la boîte, même si le programme promet de n'en lire qu'une partie. Donnez donc à Scout une boîte qui ne contient que des alertes, et gardez la vôtre pour vous.

Il y lit les messages des grands sites, et rien d'autre. Il n'écrit à personne, ne change rien, n'efface rien et ne suit aucun lien ([en détail](#ce-que-scout-lit-et-ce-quil-ne-fait-jamais)).

## 1. Créer une adresse pour vos alertes

Vous avez déjà une adresse qui ne sert qu'à cela ? Passez à l'[étape 2](#2-préparer-un-mot-de-passe-pour-scout).

[Créez un compte Google](https://accounts.google.com/signup) pour votre utilisation personnelle : il est gratuit, et donne une adresse Gmail. Ne la confiez qu'aux sites d'annonces.

Vous avez déjà une adresse Gmail ? Elle ne change pas : on peut en avoir plusieurs.

D'autres messageries conviennent aussi ([voir le tableau](#avec-une-autre-messagerie)), mais ni Outlook, ni Hotmail, ni Proton.

## 2. Préparer un mot de passe pour Scout

Google donne à chaque programme un mot de passe à lui, le « mot de passe d'application ». Scout ne connaîtra jamais celui de votre compte, et vous pourrez lui retirer le sien quand vous voudrez.

1. **Regardez quel compte est ouvert.** Sur les pages de Google, cliquez sur le rond en haut à droite, avec votre photo ou votre initiale : le menu doit montrer la nouvelle adresse. S'il montre la vôtre, choisissez l'autre dans ce menu, ou « Ajouter un compte ». Refaites-le sur chacune des deux pages qui suivent.
2. **Activez la [validation en deux étapes](https://myaccount.google.com/signinoptions/two-step-verification).** C'est obligatoire : sans elle, Google ne donne pas de mot de passe d'application. Elle ne vaut que pour ce compte, et Scout n'aura jamais de code à vous demander. Pour ouvrir ce compte ailleurs, Google demandera son mot de passe, puis une confirmation sur votre téléphone. Le plus simple : donnez votre numéro et recopiez le code qui arrive. Si cette page a changé, [l'aide de Google](https://support.google.com/accounts/answer/185839?hl=fr) dit où trouver ce réglage.
3. **Créez un mot de passe d'application.** Vous ne l'inventez pas : Google le fabrique, vous le copiez.
   - Ouvrez [cette page](https://myaccount.google.com/apppasswords). Si Google redemande un mot de passe, c'est celui du compte des alertes.
   - Elle montre une case vide, pour le nom de l'application. Écrivez-y « Scout » : c'est une étiquette, pour vous y retrouver plus tard.
   - Cliquez sur « Créer ». Une fenêtre montre 16 lettres, en quatre blocs, du genre `abcd efgh ijkl mnop`.
   - Copiez-les, et laissez cette fenêtre ouverte jusqu'à la fin de l'étape 3 : Google ne les montrera plus.

**Google répond « Impossible de valider votre identité » ?** Il bloque ces réglages quand il ne connaît pas votre appareil ou votre numéro depuis [au moins sept jours](https://support.google.com/accounts/answer/7162782?hl=fr). Inutile d'insister :

- Essayez une fois depuis un appareil où ce compte est ouvert depuis plus longtemps, votre téléphone par exemple.
- Sinon, ajoutez un numéro de téléphone de récupération à ce compte, ouvrez-le dans l'application Gmail de votre téléphone, et revenez dans sept jours.
- En attendant, passez à l'[étape 4](#4-créer-une-alerte-sur-chaque-site) : les alertes s'accumulent dans la boîte. Une fois branché, Scout lira celles des trente derniers jours.

Page fermée trop tôt ? Supprimez ce mot de passe dans la liste, et créez-en un autre. Inutile de le noter ailleurs : Scout le retient pour vous.

Google écrit que ces mots de passe « ne sont pas recommandés » ([son aide](https://support.google.com/accounts/answer/185833?hl=fr)), parce qu'ils ouvrent la boîte sans passer par votre téléphone. Au pire, celui qui volerait le vôtre lirait vos alertes et pourrait écrire depuis cette adresse. C'est pour cela qu'elle ne doit servir à rien d'autre.

## 3. Les donner à Scout

1. Dans Scout, ouvrez « Sources », descendez jusqu'à « Grands sites » et cliquez sur « Brancher mes alertes ».
2. À l'étape 3, écrivez la nouvelle adresse et collez les 16 lettres, avec ou sans leurs espaces. N'écrivez pas le mot de passe de votre compte Google : il serait refusé.
3. Cliquez sur « Brancher cette boîte ».

Scout essaie aussitôt de l'ouvrir. C'est réussi quand, après quelques secondes, il écrit sous votre adresse : « La boîte répond ». Les quatre étapes ont alors disparu, et les liens vers les sites les remplacent. Si la recherche est arrêtée, il essaiera dès que vous la relancerez.

Ne donnez ce mot de passe qu'à cette page, jamais dans une conversation avec Claude. Deux fenêtres peuvent s'ouvrir :

- **Votre ordinateur** demande votre accord pour ouvrir son trousseau, l'endroit où il range les mots de passe. Il peut parler de « Python », le langage dans lequel Scout est écrit. Acceptez : sur un Mac, c'est « Toujours autoriser ». S'il réclame le mot de passe du trousseau « session », c'est d'ordinaire celui qui ouvre votre Mac.
- **Votre navigateur** propose de retenir le mot de passe : refusez, c'est inutile.

## 4. Créer une alerte sur chaque site

Faites-le sur Leboncoin, SeLoger, PAP et Bien'ici. Une fois la boîte branchée, « Grands sites » donne un lien vers chacun, et un bouton pour copier l'adresse.

1. Faites votre recherche : le même lieu, le même type de bien et le même budget que dans Scout. Laissez le reste vide, comme le jardin ou le nombre de pièces : Scout s'en charge, et ne verra jamais ce que le site a écarté.
2. Cherchez le bouton qui crée une alerte ou enregistre la recherche. Son nom change d'un site à l'autre ; l'aide de [Leboncoin](https://assistance.leboncoin.info/hc/fr/articles/360000969319-Comment-programmer-des-alertes-et-notifications-de-nouvelles-annonces-publi%C3%A9es), de [SeLoger](https://edito.seloger.com/node/23683) et de [Bien'ici](https://www.bienici.com/besoin-d-aide) en parle.
3. Donnez l'adresse réservée aux alertes. S'il faut un compte, créez-le avec elle.
4. Choisissez le rythme le plus rapide proposé.
5. Ouvrez la boîte réservée : un site y envoie parfois d'abord un message pour vérifier votre adresse. Cliquez vous-même sur son lien, car Scout n'en suit aucun. Chez Gmail, le rond en haut à droite passe d'une boîte à l'autre.

Vous avez déjà un compte sur l'un de ces sites ? N'y changez pas votre adresse : tous ses autres messages suivraient. [Faites plutôt suivre ses alertes](#vous-recevez-déjà-des-alertes-ailleurs).

Scout lit de la même façon les alertes de Logic-Immo, Figaro Immobilier, Ouest-France Immo et ParuVendu.

## Vérifier que les alertes arrivent

Revenez sur « Sources ». « Grands sites » dit combien d'alertes chaque site a envoyées en trente jours, et combien d'annonces Scout y a lues : la même revient parfois dans plusieurs alertes.

- **Rien encore ?** Un site n'écrit que si une nouvelle annonce correspond : cela peut prendre quelques jours. Scout regarde cette boîte toutes les dix minutes ([réglable](../architecture.md#réglages-techniques)), tant que votre ordinateur est allumé et que la recherche tourne. Sinon, les alertes l'attendent, trente jours au plus.
- **Regardez dans les indésirables**, que Gmail appelle « Spam ». Scout ne lit que la boîte de réception, onglet « Promotions » compris. Si une alerte est ailleurs, dites à votre messagerie que ce n'est pas un indésirable : chez Gmail, « Non-spam ».
- **Cherchez ces annonces dans « Nouveautés »**, avec les autres. Celles que votre recherche ne vise pas, dans une autre commune par exemple, n'y sont pas.

![La même section, une fois la boîte branchée : son adresse et sa dernière lecture, puis, pour chaque site, les annonces lues, les alertes reçues ou un lien pour créer celle qui manque](../images/alertes-recues.png)

Une alerte en dit moins qu'une annonce entière. Des critères restent donc « à vérifier ». Quand un bien vous plaît, ouvrez son annonce et [ajoutez-la vous-même](#ajouter-une-annonce-vous-même) : Scout complétera ce qu'il en sait.

## Ajouter une annonce vous-même

Sous « Grands sites », « Ajouter une annonce » ouvre une page qui en reçoit une à la fois :

- par [copier-coller](extension.md#sans-rien-installer), avec n'importe quel navigateur ;
- par l'[extension du navigateur](extension.md), d'un clic quand l'annonce est affichée.

## Vous recevez déjà des alertes ailleurs

Gardez-les, et faites suivre ces messages, et eux seuls, vers l'adresse réservée :

- **depuis Gmail**, avec un [filtre](https://support.google.com/mail/answer/10957?hl=fr). Google envoie d'abord un message à l'adresse réservée : ouvrez-le et cliquez sur son lien ;
- **depuis une autre messagerie**, avec une règle qui les « redirige ». Ne choisissez pas « transférer » : le message semble alors venir de vous, et Scout ne reconnaît plus le site.

## Ce que Scout lit, et ce qu'il ne fait jamais

- **Il regarde d'abord l'enveloppe** de chaque message reçu : l'expéditeur, la date, la taille. Il n'ouvre que ceux des grands sites, reçus depuis moins de trente jours.
- **Il ne change rien.** Aucun message n'est modifié ni supprimé, ni même marqué comme lu. Il n'écrit à personne et ne suit aucun lien.
- **Claude aide quand il le faut.** Il reçoit les lignes d'une alerte que Scout n'a pas su lire seul, puis lit les annonces comme celles des autres sites. Scout en efface d'abord les numéros de téléphone et les adresses e-mail. Claude ne voit jamais votre mot de passe.
- **Le mot de passe reste dans le trousseau de votre ordinateur**, et nulle part ailleurs. Sans trousseau sûr, Scout refuse de le garder et vous le dit.

## Avec une autre messagerie

Gmail reste le chemin conseillé. Voici ce que disent les autres, au 26 décembre 2026 :

| Messagerie | À savoir avant | Mot de passe à donner à Scout |
|---|---|---|
| Yahoo | Le mot de passe d'application n'est pas offert à tous les comptes. Utilisez un navigateur où le vôtre est ouvert depuis quelques jours ([aide](https://fr.aide.yahoo.com/kb/SLN15241.html)) | Un mot de passe d'application : [sécurité du compte](https://login.yahoo.com/account/security), « Connexions externes », « Créer un mot de passe d'application » |
| iCloud | Il faut l'identification à deux facteurs ([aide](https://support.apple.com/fr-fr/102654)) | Un mot de passe d'application : [compte Apple](https://account.apple.com), « Connexion et sécurité », « Mots de passe pour applications » |
| Orange, Wanadoo | Sur une boîte récente, il faut peut-être autoriser les « Protocoles POP ou IMAP », dans ses réglages, « Sécurité » | De préférence un mot de passe à part : [espace client](https://espace-client.orange.fr/compte/securite), « Générer ». Dès qu'il existe, celui du compte ne marche plus dans aucun logiciel |
| GMX | Activez les « Fonctions POP3/IMAP » dans « E-mail », « Paramètres » ([aide](https://support.gmx.fr/pop-imap/toggle.html)). GMX les coupe après une longue absence | Un mot de passe d'application : « Options de sécurité », « Gérer les mots de passe spécifiques aux applications » ([aide](https://support.gmx.fr/security/2fa/application-specific-passwords.html)) |
| Free | Après plusieurs mois sans visite, la boîte ne reçoit plus rien. L'ouvrir sur le site de Free la réveille ([aide](https://assistance.free.fr/articles/1961)) | Celui de la boîte |
| La Poste | Pas avec une adresse « temporaire ». Donnez l'adresse entière, pas un alias | Celui de la boîte |
| SFR, Neuf, Bouygues | Leur aide n'en dit rien | Essayez celui de la boîte |
| Une autre | Scout vous demandera le nom de son serveur : cherchez « IMAP » dans son aide | Ce que dit cette aide |

Outlook, Hotmail et Live ne laissent plus un programme lire une boîte avec un mot de passe. Proton ne le permet que par son propre logiciel, payant. Scout vous le dit avant tout essai.

## Arrêter

1. Dans Scout, « Sources », « Grands sites », cliquez sur « Ne plus lire cette boîte ». Scout oublie l'adresse et son mot de passe. Les annonces déjà trouvées restent.
2. Chez Google, supprimez « Scout » de vos [mots de passe d'application](https://myaccount.google.com/apppasswords). Celui-là n'ouvrira plus rien.
3. Sur chaque site, supprimez votre alerte : Scout ne peut pas le faire à votre place.

L'adresse reste à vous. Gardez-la pour plus tard, ou supprimez ce compte chez Google.

## Ça ne marche pas

| Ce que vous voyez | Que faire |
|---|---|
| Google ne propose pas de mot de passe d'application | La validation en deux étapes n'est pas active, ou ne tient qu'à une clé de sécurité, ce petit appareil que l'on branche : ajoutez-y votre téléphone. Un compte tenu par une entreprise, une école ou une autre organisation n'y a pas droit, ni un compte sous Protection Avancée : créez un compte ordinaire |
| Le mot de passe est refusé | Donnez les 16 lettres créées pour Scout, pas le mot de passe du compte. S'il marchait jusque-là, vous avez peut-être changé celui du compte, ce qui annule ces lettres : créez-en d'autres. Scout attend le nouveau sans rien essayer d'ici là, pour que la boîte ne soit pas bloquée |
| Vous avez branché votre boîte personnelle | Cliquez sur « Ne plus lire cette boîte », puis supprimez « Scout » de vos [mots de passe d'application](https://myaccount.google.com/apppasswords). Scout n'y a ouvert que les messages des grands sites, et n'y a rien changé |
| Scout n'arrive pas à joindre la boîte | Vérifiez votre connexion Internet. Scout réessaiera tout seul. S'il n'a encore jamais lu cette boîte, regardez aussi « Corriger l'adresse ou le serveur » |
| Scout nomme ceux qui écrivent dans cette boîte, et aucun n'est un grand site | Si c'est une messagerie, comme gmail.com, vos alertes ont été transférées : voir [Vous recevez déjà des alertes ailleurs](#vous-recevez-déjà-des-alertes-ailleurs). Sinon, vérifiez que c'est la bonne boîte |
| Aucune alerte d'un site, ou des messages sans annonce | Voir [Vérifier que les alertes arrivent](#vérifier-que-les-alertes-arrivent). Sur le site, assurez-vous que l'alerte existe et qu'elle part vers la bonne adresse |
| Scout n'a pas su lire des annonces, ou n'a pas réussi à ouvrir des messages | Ce n'est pas de votre fait. Ouvrez la boîte et ajoutez ces annonces vous-même. Si cela arrive souvent avec un site, il a peut-être changé ses messages : signalez-le par un [ticket](https://github.com/G-RELIQUET/Scout/issues). Il est public : n'y copiez pas l'alerte |
