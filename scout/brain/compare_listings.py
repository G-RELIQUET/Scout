"""Whether two listings are about the same home, when the rules can't tell."""

import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import accumulate

from scout.brain.calls import Asks
from scout.brain.figures import figures_of
from scout.brain.prompts import AT_ONCE, PATIENCE, ROOM, instructions, numbered, shown
from scout.brain.proofs import Written
from scout.brain.schemas import (
    Comparing,
    Sheet,
    comparison_format,
    presentable,
    read_comparisons,
)
from scout.core.pairs import Comparison, Likeness

TASK = "compare_listings"  # its name in ``brain_calls``


@dataclass(frozen=True, slots=True)
class Pair:
    """Two listings as Claude is shown them, from two sites most of the time."""

    one: Sheet
    other: Sheet
    # What the fields of each page say, in French, one line each: « Maison à Rezé, 112 m²,
    # terrain 640 m², 5 pièces, DPE C, 389 000 € ». Written by Scout, never by a site.
    fields: tuple[str, str]


async def compare_listings(
    brain: Asks, pairs: Sequence[Pair], *, model: str
) -> dict[int, Comparison]:
    """An answer for each pair, by place in ``pairs``. One that Claude left out is missing.

    One question, whatever their number: the caller goes by ``how_many_pairs``. Raises what
    ``Brain.ask`` raises, and ``BrainReplyError`` for an answer outside the format.

    - Instructions: ``scout/prompts/compare_listings.md``. Format: ``comparison_format`` in
      ``schemas.py``.
    - ``SAME`` needs a detail that both texts give and that few homes of a town share, with the
      words of each one. ``DIFFERENT`` needs two details that can't be true of the same home:
      not two sizes of its garage, that each agency measures its own way.
      Words that are not in their listing prove nothing: the answer becomes ``UNSURE``.
    - Agencies often copy the same sentences from one home to the next: a sentence that would
      suit any home proves nothing, even word for word.
    - ``reasons``: composed by Scout around the words of the two texts, ready for the page.
    """
    if not pairs:
        return {}
    answer = await brain.ask(
        TASK,
        numbered([shown(sheet) for pair in pairs for sheet in _both(pair)], _notes(pairs)),
        system=instructions(TASK),
        schema=comparison_format(),
        model=model,
        seconds=PATIENCE,
    )
    found = read_comparisons(answer, [_both(pair) for pair in pairs])
    return {place: _concluded(comparing, pairs[place]) for place, comparing in found.items()}


def how_many_pairs(pairs: Sequence[Pair]) -> int:
    """How many of these, from the first one on, go together in one question. At least one."""
    lengths = accumulate(sum(len(shown(sheet)) for sheet in _both(pair)) for pair in pairs)
    return max(sum(length <= ROOM for length in list(lengths)[: AT_ONCE // 2]), min(len(pairs), 1))


def worth_asking(pair: Pair) -> bool:
    """Whether the two texts share anything that could make them one home.

    When they don't, whatever Claude says of them would come out as ``UNSURE`` or ``DIFFERENT``:
    they stay apart, without a question.
    """
    # Without capitals: a quote may begin with any word, and a name can't be told there.
    return _proven([(shown(pair.one).casefold(), shown(pair.other).casefold())], pair)


def _both(pair: Pair) -> tuple[Sheet, Sheet]:
    return pair.one, pair.other


def _notes(pairs: Iterable[Pair]) -> Iterator[str]:
    """What Scout says above each listing: which pair it belongs to, and the fields of its page."""
    for number, pair in enumerate(pairs, 1):
        for rank, fields in zip(("première", "seconde"), pair.fields, strict=True):
            yield f"Paire {number}, {rank} annonce. Sa page indique : {' '.join(fields.split())}"


# --- What the proofs are worth ------------------------------------------------------------

_AT_MOST = 3
"""Reasons shown to the user."""


def _concluded(found: Comparing, pair: Pair) -> Comparison:
    """What Claude says, as long as it is proven. ``UNSURE`` otherwise.

    What two texts share is no proof of a single home when both speak of the same building or
    estate, whatever Claude makes of it: the neighbours have it too.
    """
    proofs: Sequence[tuple[str, str]] = ()
    if found.likeness is Likeness.DIFFERENT:
        proofs = [
            one
            for one in found.apart
            if not (_same_words(*one) or _told_their_own_way(*one) or _asked(one, pair))
        ]
    elif found.likeness is Likeness.SAME and not found.apart and not found.neighbours:
        proofs = [one for one in found.alike if _reason(*one) and not _asked(one, pair)]
        proofs = proofs if _proven(proofs, pair) else ()
    reasons = tuple(dict.fromkeys(filter(None, (_reason(*proof) for proof in proofs))))
    return Comparison(found.likeness if reasons else Likeness.UNSURE, reasons[:_AT_MOST])


def _same_words(one: str, other: str) -> bool:
    return Written.of(one).glued == Written.of(other).glued


def _told_their_own_way(one: str, other: str) -> bool:
    """« Garage de 18 m² » and « garage de 30 m² », « 31 lots » and « 10 lots »: of the real pairs
    that Claude set apart for this, all were one home. And ``DIFFERENT`` is for good: no proof
    that the rules find later would bring the two listings together. Several rooms at once,
    « chambres de 9, 10 et 16 m² », are no longer a way of measuring.
    """
    if _MEASURES.search(one) and _MEASURES.search(other):
        return False
    quotes = [Written.of(quote).plain for quote in (one, other)]
    return all(map(_COUNTED.search, quotes)) or any(map(_DOWNSTAIRS.search, quotes))


_COUNTED = re.compile(
    r"(?<!\d)\d+(?:[.,]\d+)? ?(?:m2|m|metres?|ares?|lots?|logements?|euros?|€|places?|voitures?"
    r"|vehicules?|pieces?|chambres?)(?!\w)|\b(?:double garage|garage double)\b"
)
_DOWNSTAIRS = re.compile(r"\b(?:vie de|semi)[ -]plain[ -]pied\b")
"""There is a bedroom on the ground floor. There may be others upstairs."""


def _asked(proof: tuple[str, str], pair: Pair) -> bool:
    """« Vous cherchez une ancienne forge ? » says nothing of the home."""
    for quote, sheet in zip(proof, _both(pair), strict=True):
        for words in quote.split(" … "):
            there = r"\s+".join(map(re.escape, words.split()))
            signs = re.findall(there + r"[^.!?\n]*(\??)", sheet.text)
            if signs and all(signs):
                return True
    return False


def _proven(proofs: Iterable[tuple[str, str]], pair: Pair) -> bool:
    """Whether these words, each with its counterpart in the other listing, share something that
    few homes have and that the fields of the pages don't already say.

    One word that few listings use is enough, « forge », or an amount, « 1 186 € ». Anything else
    needs a second proof: a figure that isn't round, « 17 m² », a year, or a name, « impasse des
    Capucines », that all the neighbours could give. « Jardin clos », « séjour de 30 m² » and « à
    7 minutes de la gare » are worth nothing: they can't make two listings one, even if Claude
    says so. Nor can the figures of a home that may have a twin, whose rooms, charges and works
    are the same.
    """
    told = Written.of(" ".join(pair.fields)).plain
    words, names, figures = set[str](), set[str](), set[float]()
    for one, other in proofs:
        first, second = (_NOT_ITS_OWN.sub(" ", Written.of(quote).plain) for quote in (one, other))
        words |= _stems(first) & _stems(second)
        names |= _names(one) & _names(other)
        theirs = sorted(figures_of(second))
        figures |= {figure for figure in figures_of(first) if _about(figure, theirs)}
    words -= _stems(told) | _ordinary()
    if _may_have_a_twin(pair):
        return bool(words - names)
    known = sorted(figures_of(told))
    # Beyond, it is a postcode, or the number of an agent.
    precise = [one for one in figures if 5 <= one < 10_000 and not _about(one, known)]
    amounts = [figure for figure in precise if figure >= 1000 and not 1800 <= figure < 2100]
    others = len(amounts) + sum(figure % 10 > 0 for figure in precise) + bool(words & names)
    return bool(words - names) or others > 1


def _may_have_a_twin(pair: Pair) -> bool:
    """On the next floor, for anything but two houses. Next door, when one of the texts tells."""
    houses = all(fields.startswith(_A_HOUSE) for fields in pair.fields)
    return not houses or any(_NEXT_DOOR.search(Written.of(one.text).plain) for one in _both(pair))


_A_HOUSE = "Maison"
"""How Scout begins the fields of its page."""
_NEXT_DOOR = re.compile(
    r"\b(?:constructeur|en bande\b|jumel|lotissement|programme\b|promoteur|vefa\b"
    r"|residences?\b(?! (?:principale|secondaire)))"
)
_NOT_ITS_OWN = re.compile(
    r"(?<!\d)\d+(?:[.,]\d+)? ?(?:%|(?:min|mn|minutes?|h|heures?|km|m|metres?|janvier|fevrier|mars"
    r"|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre)\b(?! carre))"
)
"""A distance, a date, a rate: true of the neighbours too, or of another sale."""


def _names(quote: str) -> set[str]:
    """Of a street, an estate, a town. The first word may only have the capital of a sentence."""
    words = re.findall(r"[^\W\d_]+", quote)[1:]
    return _stems(Written.of(" ".join(word for word in words if word[0].isupper())).plain)


def _about(figure: float, others: Sequence[float]) -> bool:
    """Two agencies round « 11,85 m² » their own way. Not a year, nor an amount. ``others`` are in
    order: a listing may give thousands of them."""
    margin = 1 if figure < 1000 else 0
    nearest = bisect_left(others, figure - margin)
    return nearest < len(others) and others[nearest] <= figure + margin


def _stems(plain: str) -> set[str]:
    """« voutee » and « voutes » begin the same way, « four » and « fours » too. So does a rare word
    now and then: « photographe » is lost behind « photovoltaique »."""
    return {word.rstrip("sx")[:5] for word in re.findall("[a-z]{4,}", plain)}


@cache
def _ordinary() -> frozenset[str]:
    return frozenset(_stems(Written.of(_ANY_HOME).plain))


# --- What the user reads --------------------------------------------------------------------

_LONGEST_WORDS = 80
_AMOUNT = re.compile(r" ?(?:€|\beuros?\b)", re.I)
_FIGURE = r"[1-9]\d{0,2}(?:[.,]\d{1,2})?"
_MEASURES = re.compile(
    rf"(?<![\d.,])(?<!\d, )(?<!\d et ){_FIGURE}(?:(?:,| et) {_FIGURE}){{1,9}} ?m[²2]"
)
"""« 10,8, 12,2 et 14,7 m² », from its first figure on: a telephone number begins with a zero."""


def _reason(one: str, other: str) -> str | None:
    """In Scout's own words, around those of the two listings. The page puts a comma after it.
    None when they can't be shown."""
    if not (_may_be_shown(one) and _may_be_shown(other)):
        return None
    one, other = _in_short(one), _in_short(other)
    if _same_words(one, other):
        return f"« {one} » dans les deux annonces"
    return f"« {one} » dans l'une et « {other} » dans l'autre"


def _may_be_shown(quote: str) -> bool:
    """Neither a contact, nor a link, nor an order. An amount can, since it is a listing that says
    it, and several measures in a row too, that would pass for a telephone number."""
    return presentable(_MEASURES.sub("m²", _AMOUNT.sub("", quote)), quote) is not None


def _in_short(quote: str) -> str:
    quote = " ".join(re.sub("[«»]", " ", quote).split())
    if len(quote) <= _LONGEST_WORDS:
        return quote
    cut = quote[:_LONGEST_WORDS]
    return (cut.rpartition(" ")[0] or cut).rstrip(" ,;:") + " …"


# --- What any home has ------------------------------------------------------------------------

_ANY_HOME = """
    abri acier adoucisseur aérothermie alarme alcôve allée américain appartement appentis arbre
    ardoise arrosage ascenseur aspirateur aspiration atelier attique automatique auvent baie
    baignoire bain balcon ballon balnéo banne barbecue bardage bassin bastide bâtisse batterie
    bibliothèque blindé boiserie borne boxes brasero bricolage buanderie bureau cabanon cabinet
    caméra camping carport carreau carrière cathédrale cave cellier cellulose centenaire chalet
    chambre chanvre charpente charrette chaudière chauffage chaume chaumière chaussée chaux
    cheminée chêne chenil chevron ciment citerne clapier climatisation climatiseur cloison clôture
    coffre coin colimaçon colombage combles composite convecteur corniche coulissant couloir cour
    coursive court crédence crépi cuisine cuisson cuivre cuve cyprès dalle damier débarras
    dégagement demeure dépendance digicode domotique douche dressing duplex échoppe éclairage
    écurie élément enduit enfilade entrée entresol escalier espace étage étang évier extérieur
    façade faïence fenêtre ferme fermette filtration finition fioul flux fonte forage fosse four
    foyer fruitier galandage galerie garage garrigue gazon génoise géothermie gîte granulé gravier
    grenier hall hammam hangar haussmannien hongrie hôtel hotte house hydromassage îlot immeuble
    induction inox insert intérieur interphone italienne jacuzzi jardin kitchenette laine lambris
    lavabo lavande lave laver liège linge lingerie litre local loft logement loggia longère lustre
    maison maisonnette manège mansarde marbre mare mazot meneau menuiserie métallique meuble
    meulière mezzanine miroir moquette mosaïque moulure mur niveau nuit olivier osmoseur ossature
    ouate paille pain palier palmier panneau papier parc parcelle parental parking parpaing parquet
    patio pavé pavée pavillon pellet pelouse penderie penthouse pergola perron persienne pétanque
    photovoltaïque pièce pinède piscine placard plafond plain plan plancha plancher plante plaque
    plateau plomberie pluie pluvial poêle ponton pool porche portail porte potager poulailler
    poutre prairie préau programmable propriété puits quartz radiateur rangement recharge
    récupérateur récupération réfrigérateur remise résidence restanque robinet rooftop rosace
    ruisseau salle salon sanibroyeur sanitaire sauna sèche sectionnelle séjour septique serre
    serviette solaire solarium sols souplex souterrain spot stationnement stockage store stratifié
    stuc studette studio suite surface synthétique teck terrain toilette toit toiture tomette
    tonnelle torchis trampoline travertin triplex trumeau tuile vaisselle vasque véhicule vélo
    velux ventilation véranda verger verrière versailles vestiaire vestibule vidéosurveillance
    vigne villa visiophone vitrage vitrine voiture volet volume zellige

    absolu accessible agréable agrémenter aisé aisée alliant amateur ambiance aménager amoureux
    ancien annexe appréciable arboré atmosphère atout attenant attractif atypique authentique beau
    beige belle bien bioclimatique blanc bleu bleue bois bonne bourgeois brun brune brut brute
    cachet cadre calme campagne caractère carrelage chaleureux charme citadin clair clarté clos
    close cocon cœur complet confort contemporain convivial coquet cosy déco décoration dédié
    délicieux design détail dimension discret distinguer dominant doter double douceur douillet
    doux dynamique éclat écologique écrin élégant emblématique énorme ensemble ensoleillé
    entièrement époque épuré équipé esprit essentiel esthétique excellent exception facile famille
    fluide fonctionnel gamme garantir généreux goût grand gris grise harmonieux havre historique
    hiver hôte idéal idée image imaginer immense impeccable imprenable incroyable indéniable
    indépendant individuel industriel inspirant intégrer intimité invité irréprochable joli jolie
    juste large léger libre ligne lumière lumineux luxe magistral magnifique maîtresse majestueux
    majeur manger mansardé massif matériau meilleur mitoyen moderne modulable moment motorisé
    naturel neuf nicher noble noir noire nombreux occasion opportunité optimal origine ouvert ouvre
    paisible paix panoramique parfait partager particulier passant passif paysager pépite perle
    perspective petit plaisir polyvalent pratique précieux prestation principal privatif privilégié
    propice qualité raffiné rapide rare rayon récent réception réel réelle regard remarquable
    répartir repas rêve rêver rouge rustique sain saine saison sécurisé séduire séduisant sensation
    séparer serein sérénité simple singulier situé soigné soin soirée solide somptueux spacieux
    spécial spectaculaire style sublime superbe supplémentaire surprise traditionnel tranquille
    traversant typique ultra unique urbain vaste verdoyant verdure véritable vert verte vivant
    vivre vrai vraie

    accéder accès alpage arrêt arrivée assainissement autoroute avenue axes balade bord botanique
    boulangerie boulevard café canal centre champ cinéma circulation cité collège commerce
    commodité commune courée crèche culturel déplacement domaine dune école église emplacement
    enfant environnement établissement étudiant exposé face forêt frontière gare géographique golf
    hameau hectare hôpital impasse kilomètre limite lisière loisir lotissement lycée mairie marais
    marché médiathèque mètre métro minute montagne nord orienté ouest pâture périphérie pharmacie
    pied piéton place plage plein pont port primaire privé proche promenade provençal proximité
    quai quartier recherché rejoindre remparts rivière rocade ruelle rues scolaire secteur sentier
    skis soleil sport surplomber terre torrent train trajet tram tramway transport université
    urbanisme vallée vignoble village ville voie voisin zone

    absence actuel adapté agrandissement aluminium amélioration amiante année architecte bâti
    bâtiment bâtir béton branchement brique changer combiner conception condensation consommation
    construction créer datant décennale déploie développer division durable économique édifié
    efficace égout électrique émission énergie envisager équilibre ériger état évoluer évolution
    excessif existant extension faire fibre finir global gratuit gros habitable hauteur installer
    isolation isoler modifié moteur norme ouvrir peinture performant phonique pierre pompe pose
    possibilité potentiel prévoir production projet rafraîchir réaliser réaménager récemment
    redistribuer refait réhabiliter réinventer relevé remplacement remplacer rendement renforcer
    renouveler rénover repenser reprise réseau restaurer réversible revêtement roulant standard
    structure suspendu système technique thermique total travaux type usage valoriser végétalisé
    zinc

    abonnement accueillir achat acheter acquéreur acquisition acte actif activité adresse affaire
    affiche agence agent amis annonce annuel anomalie appel apporter article assurer aujourd'hui
    avis bail baisse barème base bénéficier besoin bonus bouquet budget capacité carte charge
    chercher choisir choix citya classe climat code colocation composer compris compte concrétiser
    configuration conseiller contact coordonnées copropriété couple courant coûts débroussaillement
    découvrir demander démarchage description desservir détention diagnostic différent direct
    disponible distribution donner dossier écart éditorial enchère envie équipe estimation étude
    euro examen exclusif exiger exploiter façonner facture financier fiscal foncia foncier fonds
    frais france futur gardien géorisques gestion gouv groupe hésiter honoraires http identité
    immatriculer immédiat immo immobilier implanté impôt inclus indexé information institution
    intérêt intervenir investir jeune jeux journée laforêt laisser légal libéral lire locatif
    location loué louée louer loyer mail mandat manquer médical mensuel monétaire montant moyen
    multiple nécessiter négocier notaire nouveau numéro obligation obtenir occupant occuper office
    offrant offre offrir optique organiser orpi part patrimoine performance permettre personnaliser
    personne photo planifier point possession poste preneur présence présenter prise prix procédure
    profession profiter programmer prolonger promettre proposer provision publier quotidien
    raccordement rapport recevoir rédiger référence règlement rencontrer renseignement rentable
    rente répondre représenter réserver responsabilité responsable reste retirer retrait réunir
    revenu risque routier rsac safti saisir service siècle signer site situation société solution
    souhaiter stratégique succession suivi syndic tantième tarder taxe télétravail titulaire
    trouver urgent usufruit utile valeur validité value vendeur vendre vendu venez vente viager
    vient virtuel visite votre xixe xvie xviie xviiie

    abriter accompagner adolescent affirmer afin ailleurs aimer ainsi ajouter alimenter allier
    alors amener angle appoint après arrière artisan associer aucun aussi autant autonomie autour
    autre auxquels avant avec avoir beaucoup bouche bout celle certain cette ceux chacun chance
    chaque chez cinq cinquante cinquième clés concevoir conférer conjuguer connexion continuité
    contre convenir corps correct coté côté coup couvert couvrir créant création dans dater
    davantage début dehors déjà déjeuner demi depuis dernier derrière dessous dessus destiner deux
    deuxième devant devenir dévoiler dînatoire divers dizaine donnant dont doté dotée droit durant
    effectuer effet également elle emménager encore endroit enfin engagement enrichir ensuite
    entourer étant étendre étés être faible faisant fait faites favoriser fermé flexibilité fois
    font formant former fort forte gagner garder garer grâce habiller haut hors hyper important
    imposer inertie intelligence issue jamais jouer jour jusque latéral lecture lequel leur lieu
    long longtemps longue lors lorsque lots machine main maintenant mais manière manuel matin
    maximiser mélange mêler même mené mener mériter mesure mettre mieux mille mise mixte mobilier
    mode moindre moins mois moto murs neuve notamment noter notre nous objet œuvre offerte opérer
    ordre oublier ouvrant parmi partout passer paver penser peut plus plusieurs posée poser
    posséder pour pourquoi pourra pouvant premier prendre préparer près presque prêt prête primo
    puis puisque quant quarante quatre quatrième quelque quête quoi regrouper relier remettre repos
    reposer réputé résolument ressembler retenir retrouver révéler sans savoir second sein selon
    semi sens sept sera seul seulement sixième soit soixante somme sont soumis sous suffire suivant
    suivre surtout tablée taille tandis tard tel tels temps tenir terminer titre toucher toujours
    tourner tous tout toute trente très triple trois troisième trop univers utiliser valise variée
    venir vers vide viennent vingt vite vitré voici voir voulez vous zéro
"""
"""What most listings say, in the words that they use: it proves nothing, whoever writes it. Names
aside, nearly all the words that one real listing in a hundred holds are here.

So are those of one kind of home, however few: « loggia », « moulures », « toitures de chaume »,
« toilettes sèches ». Two listings are only held side by side when they look alike, and two old
farms, or two ecological houses, have all that. Claude forgets it now and then.

A missing word lets a doubtful proof through, and Claude is still there to refuse it."""
