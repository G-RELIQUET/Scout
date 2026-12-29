# Cadrage

État au 27 décembre 2026 : cadrage validé. Six [jalons](roadmap.md) sont écrits et en essai : le socle, la collecte, le tableau de bord, la lecture par Claude, les grands portails et la couverture élargie.

## Ce que Scout fait

Scout cherche un logement à votre place. Vous décrivez votre recherche une fois. Tant qu'il tourne, il relève les nouvelles annonces plusieurs fois par jour, écarte celles qui ne correspondent pas, dit pourquoi il garde les autres, puis les range, notées, dans un tableau de bord. Il tourne sur votre ordinateur, avec votre propre abonnement Claude.

Il se compose de deux moitiés indépendantes, reliées par une base de données :

| | Recherche | Présentation |
|---|---|---|
| Rôle | Relever, trier, noter | Montrer, régler, décider |
| Fonctionne | En boucle, sans personne devant l'écran | Quand vous ouvrez le tableau de bord |
| Utilise Claude | Pour lire les descriptions et noter | Pour préremplir les critères à partir d'une phrase |
| Écrit | Annonces, prix, notes | Critères, biens gardés ou écartés, notes |

## Ce que Scout ne fait pas

- Il ne contacte ni agence ni vendeur.
- Il ne contourne aucune protection : captcha, blocage, connexion obligatoire.
- Il ne republie pas les annonces. Chaque fiche renvoie à l'annonce d'origine.
- Il ne donne pas d'avis juridique, financier ou technique sur un bien.

## Parcours visé pour la version 1.0

1. **Installer.** Vous écrivez une phrase dans Claude Code, le programme d'Anthropic qui relie l'ordinateur à votre abonnement : « Installe Scout depuis https://github.com/G-RELIQUET/Scout et guide-moi ». Claude installe ce qui manque, vérifie que tout marche et ouvre le tableau de bord.
2. **Connecter Claude.** Scout se sert de la connexion de Claude Code. Si elle manque, il lance la connexion officielle.
3. **Décrire sa recherche.** Une phrase suffit : « maison avec jardin à 20 minutes de Nantes, 350 000 € maximum ». Scout en tire un formulaire prérempli, à corriger et à valider.
4. **Choisir ses sources.** Des réseaux d'agences à cocher, des alertes e-mail à brancher, une extension de navigateur pour les grands portails.
5. **Trier.** Les annonces arrivent classées. On garde, ou on écarte avec un motif.

## Où saisir ses critères

Dans le tableau de bord. Un fichier de configuration écarterait la plupart des utilisateurs, et une faute de frappe y passerait inaperçue.

Un fichier `scout.yaml` existe aussi, mais il est facultatif et ne contient que des réglages techniques (fréquence, seuils, port). Une recherche peut être exportée puis importée, pour la partager ou la sauvegarder.

## Pourquoi en local

- **Les règles d'Anthropic excluent un site en ligne.** Une application tierce ne peut ni proposer la connexion Claude.ai, ni faire passer des requêtes par l'abonnement de ses utilisateurs ([règles officielles](https://code.claude.com/docs/en/legal-and-compliance)). Un site « connectez votre compte Claude » est donc impossible. Les mêmes règles précisent qu'elles n'empêchent pas un utilisateur de se connecter à Claude Code, non modifié, avec son propre abonnement. Scout s'appuie sur ce cas, mais elles ne parlent pas explicitement d'un outil local comme lui (voir [Risques](#risques)).
- **Un serveur commun changerait la nature du projet.** Il rassemblerait les annonces pour tous les utilisateurs, comme Jinka, condamné en 2025 pour ses extractions sur SeLoger ([détails](sources.md#cadre-légal)).
- **Les recherches restent chez vous.** Elles sont enregistrées sur votre machine, sans serveur Scout. Une partie en sort pour que Scout fonctionne : votre phrase de départ, vos souhaits et vos critères (sans le budget ni le lieu cherché) vont à Claude, chez Anthropic, avec le texte des annonces et les alertes ou les pages envoyées que Scout ne sait pas lire seul ; l'adresse d'un trajet va au service public de l'IGN, et la commune ou la position approchée des biens retenus à ceux des prix et des risques ; les sites consultés voient quelles annonces Scout ouvre, donc la zone recherchée ; GitHub voit une fois par jour que cet ordinateur se sert de Scout, sauf si l'on coupe la recherche de nouvelles versions.

En contrepartie, Scout ne travaille que si l'ordinateur est allumé et votre session ouverte, et le tableau de bord ne s'ouvre que sur cet ordinateur. À la reprise, Scout rattrape son retard : la plupart des réseaux publient la liste complète de leurs annonces, et les e-mails attendent dans la boîte. Une annonce publiée puis retirée pendant l'arrêt lui échappe, et d'autres peuvent lui échapper sur les sites sans liste complète.

## Principes

- **Pas de modèle quand une règle suffit.** Prix, surface et distance se calculent. Claude lit le texte libre et évalue les souhaits.
- **Toute note s'explique.** Un fait tiré d'une description garde la citation qui le prouve.
- **Une information absente reste « non précisée ».** Scout ne la devine pas et n'écarte pas l'annonce en silence.
- **Une panne se voit.** Une source bloquée s'affiche comme bloquée, jamais comme « aucune annonce ».
- **L'abonnement sert d'abord à son propriétaire.** Claude limite la consommation par tranche de 5 heures et par semaine. À 80 % de l'une ou de l'autre, Scout s'arrête. Chacun peut changer ces deux pourcentages.

## Décisions

| N° | Sujet | Décision | État |
|---|---|---|---|
| D1 | Licence | AGPL-3.0, projet ouvert aux contributions. Aucune version sous une autre licence | Validé |
| D2 | Moteur | Abonnement Claude de l'utilisateur, par la commande `claude` officielle | Validé |
| D3 | Limite de 5 heures | Arrêt complet de la boucle à 80 %, reprise après la remise à zéro. Pourcentage réglable (D31) | Validé |
| D4 | Découpage | Deux moitiés, recherche et présentation | Validé |
| D5 | Méthode | Travail par jalons, aucun développement avant la fin du cadrage | Validé |
| D6 | Consignes d'agent | `CLAUDE.md` reste local ; les règles communes vont dans `CONTRIBUTING.md` | Validé |
| D7 | Saisie des critères | Dans le tableau de bord, `scout.yaml` facultatif pour la technique | Validé |
| D8 | Hébergement | En local uniquement | Validé |
| D9 | Leboncoin, SeLoger et autres grands portails | Par leurs propres alertes e-mail et par une extension de navigateur, sans robot | Validé |
| D10 | Périmètre de la 1.0 | Achat. La location vient après | Validé |
| D11 | Installation | Par Claude Code, avec une phrase (D20). Pas d'installeur à double-cliquer : il demanderait un compte Apple et un certificat Windows payants | Validé |
| D12 | Technique | Python 3.11+, FastAPI, SQLite, pages sans étape de compilation | Validé |
| D13 | Code de Sellbird | Aucune reprise. Tout est réécrit, Sellbird sert d'inspiration | Validé |
| D14 | Langues | Interface et documentation en français, code en anglais | Validé |
| D15 | Données personnelles | Téléphones et e-mails retirés des textes avant tout enregistrement ; un nom cité dans une description peut y rester. Photos affichées depuis le site d'origine, sans copie | Validé |
| D16 | Limite hebdomadaire | Même arrêt à 80 %. Pourcentage réglable (D31) | Validé |
| D17 | Accès à la messagerie | Une adresse réservée aux alertes, jamais la boîte personnelle ([détails](sources.md#alertes-e-mail-et-accès-à-la-messagerie)) | Validé |
| D18 | Couverture | La plus large possible : toutes les sources en parallèle, agences locales comprises | Validé |
| D19 | Développement | Par lots indépendants menés en parallèle, y compris par des agents Claude ([jalons](roadmap.md#ordre-et-travail-en-parallèle)) | Validé |
| D20 | Installation guidée | Une phrase écrite dans Claude Code suffit : il installe Scout, vérifie et guide. Première version au jalon 1, complétée à chaque jalon | Validé |
| D21 | Critères | [Liste](criteres.md) de 40 critères pour la 1.0, trois niveaux d'exigence, règle « à vérifier » | Validé |
| D22 | Apparence | Blanc, noir et gris, grandes photos, dans l'esprit de [Mobbin](https://mobbin.com). La couleur reste aux photos ([détails](design.md)) | Validé |
| D23 | Note | Un pourcentage calculé par Scout, sans Claude : la part de la recherche que le bien remplit. Chaque critère et chaque souhait compte autant, à moitié s'il reste à vérifier ([détails](criteres.md#la-note)) | Proposé |
| D24 | Réserves d'un site sur l'IA | Un site dont le `robots.txt` ne veut pas qu'une IA lise ses textes : Scout ne les donne pas à Claude. S'il n'écarte que les robots qui entraînent une IA, ses textes y vont, car Scout ne fait que lire pour une personne ([détails](sources.md#règles-que-le-code-impose-à-toutes-les-sources)) | Proposé |
| D25 | Agences locales | Un annuaire tiré d'OpenStreetMap est livré avec Scout (licence ODbL), au lieu d'une question posée à ce service depuis chaque ordinateur : ses règles le déconseillent, et il apprendrait où chacun cherche | Proposé |
| D26 | Temps de trajet | Vers plusieurs adresses à la fois, par exemple le travail et la famille ([détails](criteres.md)) | Validé |
| D27 | Baisses de prix | Une page et un nombre dans le menu. Le prix est suivi par bien, même remis en vente sous une autre annonce ou vendu par une autre agence. Dans le doute, Scout demande ([détails](architecture.md#les-baisses-de-prix)) | Validé |
| D28 | Suivi d'un bien | Six étapes : à contacter, à visiter, visite prévue, visité, offre faite, sans suite. Un cœur en plus, qui va avec n'importe laquelle | Validé |
| D29 | Lancement | Une commande, `scout start`, lance tout sans fenêtre à garder ouverte. Scout démarre avec l'ordinateur si on le lui demande. La clé du tableau de bord reste la même, pour qu'un favori marche toujours : risque accepté sur un ordinateur partagé ([détails](architecture.md#lancement)) | Validé |
| D30 | Versions | On installe la dernière version publiée, jamais l'état de `main`. Scout dit qu'une version plus récente existe, sans l'installer. ([détails](../CONTRIBUTING.md#publier-une-version)) | Validé |
| D31 | Pourcentages d'arrêt | Chaque utilisateur les règle dans « État », un pour la limite de 5 heures, un pour celle de la semaine, de 10 à 95 %. Un pourcentage relevé fait reprendre Scout aussitôt : c'est le seul moyen de lever un arrêt dû à l'abonnement ([détails](architecture.md#claude-et-le-garde-fou)) | Validé |

Conséquence de D1 : aucun accord particulier n'est demandé aux contributeurs. Signer ses commits suffit.

Limite de D18 : la couverture s'élargit par le nombre de sources, jamais en forçant un site ([comment](sources.md#comment-scout-élargit-sa-couverture)).

## Questions ouvertes

Sans réponse, la valeur par défaut s'applique.

| Question | Valeur par défaut |
|---|---|
| Combien de recherches en parallèle ? | Plusieurs, chacune avec son nom |
| Une personne ou un foyer sur le même tableau de bord ? | Une. Les avis par personne viennent après la 1.0 |
| À quelle fréquence relever ? | Les sites toutes les 2 heures, les alertes e-mail toutes les 10 minutes, réglable |
| Comment être prévenu ? | Dans le tableau de bord. En plus, si on l'allume dans « État » : une notification sur l'ordinateur, une par demi-heure au plus, jamais entre 22 h et 8 h, sans nom de ville ni prix ([détails](architecture.md#les-notifications)) |
| Les mentions légales que La Boîte Immo écrit pour ses clients citent leur « base de données » et interdisent d'exploiter « tout ou partie de ces données » sans accord. Cette phrase ferme-t-elle un site ? | Pour une agence locale, oui : personne ne pèse la phrase, et le doute ferme. Le Tuc et Noovimo, dont une personne a lu les conditions, contiennent la même phrase et restent lus, comme sous une clause générale. À trancher : les fermer aussi, ou ouvrir les agences |

## Risques

| Risque | Parade |
|---|---|
| Un site s'oppose à la collecte | Règles d'admission strictes, arrêt au premier refus, aucune mise en commun ([sources](sources.md)) |
| Un portail interdit l'extension dans ses conditions | Conditions à lire à la main avant la version 1.0, car ces sites refusent les robots ([ce qui reste à vérifier](sources.md#grands-portails)). Si l'un d'eux l'interdit : extension désactivée sur ce site, alertes e-mail conservées |
| Un site change ses pages | Un fichier par source, exemples de test, état visible dans le tableau de bord. L'annonce reste montrée avec ce que dit son adresse |
| Les règles d'Anthropic ne disent rien d'un outil local comme Scout, et peuvent changer | Commande `claude` officielle et non modifiée, aucun accès aux identifiants, règles relues avant chaque version. Une clé API pourra remplacer l'abonnement |
| Une annonce contient des consignes cachées pour l'IA | Claude peut seulement lire et répondre : il n'a accès ni aux fichiers, ni à Internet. Sa réponse suit un modèle fixé d'avance |
| L'annonce est incomplète ou fausse | « Non précisé » affiché, citations, lien vers l'original |
| Deux biens différents sont fusionnés par erreur | Fusion prudente, expliquée sur la fiche et toujours réversible ([détails](architecture.md#le-même-bien-sur-plusieurs-sites)) |

D'après le [centre d'aide d'Anthropic](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), les appels faits par un programme comme Scout comptent dans les limites de l'abonnement. Un changement de cette règle, annoncé pour juin 2026, est suspendu.

## Projets voisins

- [Sellbird](https://github.com/ethanplusai/sellbird) sert d'exemple : agent local en boucle, abonnement Claude, tableau de bord. Licence AGPL-3.0. Scout en reprend les idées, pas le code.
- [Fredy](https://github.com/orangecoding/fredy) est un outil de recherche immobilière auto-hébergé et très actif. En France, il couvre Leboncoin, SeLoger et Bien'ici, mais aucun réseau d'agences français. Sa licence ajoute une « Commons Clause » qui interdit la vente : son code ne peut pas être repris dans un projet AGPL. Scout s'en distingue par les réseaux et les agences locales français, la lecture des descriptions par Claude et les données publiques françaises.
