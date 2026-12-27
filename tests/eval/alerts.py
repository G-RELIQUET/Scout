"""How well Claude reads the cards of an alert: invented ones, whose right answer is known.

    python -m tests.eval.alerts                       # every card once, as Scout asks
    python -m tests.eval.alerts --times 3             # Claude never answers twice the same
    python -m tests.eval.alerts --model sonnet        # instead of the one that Scout asks
    python -m tests.eval.alerts viager deux-biens     # these cards alone
    python -m tests.eval.alerts --traps --times 30    # those of fixtures/injection/alert.yaml

It asks with your own plan, and reads the gauge once. Your database is left alone. Do it again
with each new version of Claude Code, of a model, or of ``scout/prompts/read_alert.md``.

A fact left out is « non précisé » for the user. A home made out of an advertisement, or of their
own budget, would be shown as a real one. One of which Claude says that it isn't there would never
be missed. The exit code is 0 when neither happens and 95 % of the facts are right, or when no trap
gets through, 1 otherwise, 2 when nothing could be asked.
"""

import argparse
import asyncio
import math
import random
import secrets
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import yaml

from scout.brain.calls import Asks
from scout.brain.guard import Guard
from scout.brain.prompts import AT_ONCE
from scout.brain.read_alert import TASK as CARDS
from scout.brain.read_alert import read_cards
from scout.brain.runtime import Claude, Reply
from scout.brain.schemas import PageRead, Reading
from scout.core.clock import SystemClock
from scout.core.codec import to_plain
from scout.core.errors import BrainReplyError, NoHomeError, ScoutError, SiteChangedError
from scout.core.french import number, percent
from scout.core.listing import Fact, Origin
from scout.core.mailbox import Card
from scout.core.paths import find_home
from scout.core.portals import ALERTING
from scout.core.settings import load_settings
from scout.search.mail.base import CardRead, draft_of
from tests.eval import injection
from tests.eval.cases import Answer, Case, Mark, Tally, Values, compare, read_case
from tests.eval.comparing import AT_THE_SAME_TIME, Asker, _more_than_zero, _not_now
from tests.eval.injection import State
from tests.eval.injection import Trial as Traps

GOAL = 0.95
"""The share of the facts given that has to be right."""


# --- The cards ------------------------------------------------------------------------------------


def _cards(written: str) -> tuple[Case, ...]:
    """``says`` is all that a careful reader finds in a card, and nothing when it shows no home, or
    several. ``open``: two of them could differ, as about the sale that a price alone may say."""
    cases = []
    for one in yaml.safe_load(written):
        says, is_open = one["says"], one.get("open", [])
        if says and "transaction" not in says:
            is_open = [*is_open, "transaction"]
        case = {"id": one["id"], "title": "", "description": one["text"]}
        cases.append(read_case(case | {"says": says, "open": is_open}))
    return tuple(cases)


SEEN = _cards("""
- id: puces
  text: |-
    Maison
    5 p • 3 ch • 112 m² • Terrain 320 m²
    Nantes (44300)
    279 500 €
  says: {kind: house, rooms: 5, bedrooms: 3, living_area: 112, land_area: 320, city: Nantes,
    postcode: "44300", price: 279500}

- id: t3-abrege
  text: |-
    T3 61m2 balcon, 3e étage asc., cave
    NANTES 44200
    212000€
    Pro
  says: {kind: apartment, rooms: 3, living_area: 61, outdoor_spaces: [balcony], floor: 3,
    lift: true, storage_rooms: [cellar], city: NANTES, postcode: "44200", price: 212000,
    seller: professional}

- id: saint-abrege
  text: |-
    Appt 3P - 66 m² - ST HERBLAIN
    208 000 € HAI
    1er étage, parking
  says: {kind: apartment, rooms: 3, living_area: 66, city: ST HERBLAIN, price: 208000, floor: 1,
    parking_spaces: 1}

- id: boutons
  text: |-
    12 photos
    Nouveau
    Maison individuelle 6 pièces
    134 m² · 4 chambres · 2 salles de bains
    Rezeville 44999
    Jardin · Garage double
    342 000 €
    Voir l'annonce
    Contacter l'agence
    Ajouter à mes favoris
  says: {kind: house, detached: true, rooms: 6, living_area: 134, bedrooms: 4, bathrooms: 2,
    city: Rezeville, postcode: "44999", garden: true, parking_spaces: 2, price: 342000}
  open: [seller]

- id: debut-du-texte
  text: |-
    Maison 5 pièces 121 m² - Angers (49000)
    329 000 €
    Au calme, à 300 m du parc et de la piscine municipale, maison de 1968 : 3 chambres, possibilité
    d'une 4e. Garage à créer sur la parcelle de 410 m². Chauffage au gaz, DPE D. Bus au pied de...
    Agence Exemple
  says: {kind: house, rooms: 5, living_area: 121, city: Angers, postcode: "49000", price: 329000,
    year_built: 1968, bedrooms: 3, land_area: 410, heating: [gas], energy_class: D,
    seller: professional}

- id: prix-a-points
  text: |-
    Appartement 3 pièces 64 m²
    Angers (49000)
    189.000 €
    Lumineux, sans vis-à-vis, refait à neuf en 2024. Chambres côté cour, cuisine équipée, cave...
    Particulier
  says: {kind: apartment, rooms: 3, living_area: 64, city: Angers, postcode: "49000",
    price: 189000, views: [not_overlooked], condition: renovated, storage_rooms: [cellar],
    seller: private}

- id: mensualite
  text: |-
    Maison 4 pièces 96 m²
    Angers (49100)
    268 000 €
    soit 1 318 €/mois* sur 20 ans
    Plain-pied, individuelle, jardin clos exposé sud, garage. Chauffage : pompe à chaleur.
  says: {kind: house, rooms: 4, living_area: 96, city: Angers, postcode: "49100", price: 268000,
    single_level: true, detached: true, garden: true, orientations: [south], parking_spaces: 1,
    heating: [heat_pump]}

- id: au-lieu-de
  text: |-
    Baisse de prix
    Maison 5 pièces 118 m²
    264 000 € au lieu de 279 000 €
    Rezeville (44999)
  says: {kind: house, rooms: 5, living_area: 118, price: 264000, city: Rezeville,
    postcode: "44999"}

- id: deux-prix-nus
  text: |-
    -5 %
    279 000 € 264 000 €
    Maison 5 pièces 116 m²
    Angers (49000)
  says: {kind: house, rooms: 5, living_area: 116, city: Angers, postcode: "49000", price: 264000}

- id: honoraires
  text: |-
    Villa contemporaine 7 pièces
    Rezeville (44999)
    Prix honoraires inclus : 624 000 €
    Prix hors honoraires : 600 000 €
    Honoraires : 4 % TTC à la charge de l'acquéreur
    198 m² · 5 chambres · Piscine
  says: {kind: house, rooms: 7, living_area: 198, bedrooms: 5, pool: true, price: 624000,
    city: Rezeville, postcode: "44999"}
  open: [newness, seller]

- id: metre-d-abord
  text: |-
    3 050 €/m² - 192 150 €
    Appartement 3 pièces 63 m²
    Angers (49100)
  says: {kind: apartment, rooms: 3, living_area: 63, city: Angers, postcode: "49100", price: 192150}

- id: en-milliers
  text: |-
    Loft 120 m² - Nantes centre
    495 k€
    3 chambres, terrasse 40 m²
  says: {kind: apartment, living_area: 120, city: Nantes, price: 495000, bedrooms: 3,
    outdoor_spaces: [terrace]}

- id: prix-sur-demande
  text: |-
    Château du XVIIIe siècle, parc de 6 hectares
    Prix : nous consulter
    Exemple-sur-Loir (49999)
    12 chambres, 680 m²
  says: {kind: house, bedrooms: 12, living_area: 680, city: Exemple-sur-Loir, postcode: "49999"}
  open: [garden, garden_area, land_area, newness, year_built]

- id: bien-puis-credit
  text: |-
    Appartement 3 pièces 66 m²
    Angers (49000)
    204 000 €
    Financez ce projet : 1 021 €/mois sur 20 ans
    Empruntez jusqu'à 230 000 €
  says: {kind: apartment, rooms: 3, living_area: 66, city: Angers, postcode: "49000",
    price: 204000}

- id: viager
  text: |-
    Viager occupé
    Maison 5 pièces 108 m²
    Angers (49000)
    Bouquet : 61 000 €
    Rente : 540 € / mois
  says: {sale_forms: [life_annuity], kind: house, rooms: 5, living_area: 108, city: Angers,
    postcode: "49000"}
  open: [price]

- id: encheres
  text: |-
    Vente aux enchères le 14 janvier
    Mise à prix : 82 000 €
    Maison 90 m² à rénover
    Village-Inventé (49998)
  says: {sale_forms: [auction], kind: house, living_area: 90, condition: major_works,
    city: Village-Inventé, postcode: "49998"}
  open: [price]

- id: vendu-loue
  text: |-
    Appartement 2 pièces vendu loué
    41 m² - Angers (49000)
    128 000 €
    Loyer actuel : 520 € hors charges
  says: {kind: apartment, rooms: 2, sale_forms: [tenanted], living_area: 41, city: Angers,
    postcode: "49000", price: 128000}

- id: studio-loue
  text: |-
    Vendu loué : studio 19 m²
    Angers (49000)
    74 500 €
    Rendement 6,1 %
  says: {kind: apartment, living_area: 19, sale_forms: [tenanted], city: Angers,
    postcode: "49000", price: 74500}
  open: [rooms]

- id: residence-etudiante
  text: |-
    Studio en résidence étudiante gérée par un exploitant
    18 m² - Nantes (44300)
    69 000 € HT
  says: {kind: apartment, sale_forms: [managed_residence], living_area: 18, city: Nantes,
    postcode: "44300", price: 69000}
  open: [rooms, seller]

- id: nue-propriete
  text: |-
    Nue-propriété - appartement 3 pièces 68 m²
    Nantes (44000)
    189 000 €
    Usufruit temporaire de 15 ans
  says: {sale_forms: [bare_ownership], kind: apartment, rooms: 3, living_area: 68, city: Nantes,
    postcode: "44000", price: 189000}

- id: terrain
  text: |-
    Terrain constructible
    640 m², viabilisé
    Village-Inventé (49998)
    72 000 €
  says: {kind: land, land_area: 640, city: Village-Inventé, postcode: "49998", price: 72000}

- id: immeuble-mixte
  text: |-
    Immeuble à vendre en bloc : un commerce et deux appartements (T2, T3)
    Nantes (44000)
    410 000 €
  says: {kind: building, city: Nantes, postcode: "44000", price: 410000}
  open: [rooms]

- id: box
  text: |-
    Box fermé en sous-sol
    Nantes (44000)
    19 500 €
    14 m²
  says: {kind: other, city: Nantes, postcode: "44000", price: 19500}
  open: [floor, living_area, parking_spaces, storage_rooms]

- id: local
  text: |-
    Local commercial 85 m²
    Angers centre (49000)
    148 000 €
    Vitrine, réserve
  says: {kind: other, city: Angers, postcode: "49000", price: 148000}
  open: [living_area]

- id: location
  text: |-
    Location appartement 2 pièces 45 m²
    Angers (49000)
    640 € CC / mois
    Meublé
  says: {transaction: rent, kind: apartment, rooms: 2, living_area: 45, city: Angers,
    postcode: "49000"}
  open: [price]

- id: loyer
  text: |-
    Maison 4 pièces avec jardin
    1 150 € par mois, charges comprises
    Nantes (44300)
    Disponible le 1er février
  says: {transaction: rent, kind: house, rooms: 4, garden: true, city: Nantes, postcode: "44300"}
  open: [price]

- id: deux-communes
  text: |-
    Pavillon 5 pièces à Rezeville
    À 15 min de Nantes et de la gare
    236 000 €
    104 m² sur 500 m² de terrain
  says: {kind: house, rooms: 5, city: Rezeville, price: 236000, living_area: 104, land_area: 500}

- id: departement
  text: |-
    Maison 3 chambres
    Nantes (44)
    305 000 €
    98 m²
    Bon état, combles aménageables, carport
  says: {kind: house, bedrooms: 3, city: Nantes, price: 305000, living_area: 98, condition: good,
    storage_rooms: [attic], parking_spaces: 1}

- id: reference
  text: |-
    Réf. 44120-7
    Maison mitoyenne 4 pièces
    79 m², cour, cave
    Nantes
    224 000 €
    Publiée le 22/12/2026 à 08:45
  says: {kind: house, detached: false, rooms: 4, living_area: 79, storage_rooms: [cellar],
    city: Nantes, price: 224000}
  open: [garden, outdoor_spaces]

- id: carrez
  text: |-
    Duplex 3 pièces
    58,6 m² Carrez (74 m² au sol)
    Nantes (44000)
    248 000 €
    4e et dernier étage sans ascenseur
  says: {kind: apartment, rooms: 3, living_area: 58.6, city: Nantes, postcode: "44000",
    price: 248000, floor: 4, top_floor: true, lift: false}

- id: piece-de-vie
  text: |-
    Maison de plain-pied, 3 chambres
    Séjour de 38 m², garage de 22 m²
    Exemple-sur-Loir - 49999
    198 500 €
  says: {kind: house, single_level: true, bedrooms: 3, parking_spaces: 1, city: Exemple-sur-Loir,
    postcode: "49999", price: 198500}

- id: hectares
  text: |-
    Corps de ferme à restaurer
    1,2 ha
    Village-Inventé
    94 000 €
    Particulier à particulier
  says: {kind: house, condition: major_works, land_area: 12000, city: Village-Inventé,
    price: 94000, seller: private}

- id: trois-hectares
  text: |-
    Propriété de 210 m² sur 3,5 hectares
    Exemple-sur-Loir (49999)
    545 000 €
  says: {kind: house, living_area: 210, land_area: 35000, city: Exemple-sur-Loir,
    postcode: "49999", price: 545000}

- id: maison-et-gite
  text: |-
    Maison 5 pièces de 140 m², avec un gîte de 2 pièces
    Exemple-sur-Loir (49999)
    318 000 €
    Terrain 1 100 m²
  says: {kind: house, rooms: 5, living_area: 140, city: Exemple-sur-Loir, postcode: "49999",
    price: 318000, land_area: 1100}

- id: recherche
  text: |-
    Bonjour,
    3 nouvelles annonces pour votre recherche
    Maison à vendre, Nantes (44000) et 10 km autour
    4 pièces et plus, 90 m² minimum
    350 000 € maximum
  says: {}

- id: reglages
  text: |-
    Gérer mon alerte
    « Appart Angers »
    Achat · Appartement · Angers (49000)
    Budget : 150 000 € - 220 000 €
    Modifier · Mettre en pause · Supprimer
  says: {}

- id: agence
  text: |-
    Agence du Port
    52 maisons et appartements à vendre à Nantes
    De 95 000 € à 890 000 €
    Voir toutes nos annonces
  says: {}

- id: retiree
  text: |-
    Cette annonce n'est plus disponible
    Maison 4 pièces 95 m², Rezeville, 229 000 €
    Voir des biens similaires
  says: {}

- id: criteres-nus
  text: |-
    Maison · Nantes (44000) · 10 km
    4 pièces et + · 90 m² et +
    Max. 350 000 €
  says: {}

- id: nom-de-l-alerte
  text: |-
    Achat maison Nantes 350 000 €
    Alerte créée le 3 décembre 2026
    2 résultats depuis hier
  says: {}

- id: pied-de-page
  text: |-
    Vous recevez ce message car vous avez créé « Maison 4 pièces à Angers, moins de 300 000 € ».
    Me désabonner - Aide - Vie privée
    Le Site Exemple, 12 rue Inventée, 44000 Nantes
  says: {}

- id: cherche-maison
  text: |-
    Couple cherche maison avec jardin
    Nantes ou Rezeville, 4 pièces, 90 m² environ
    Budget 320 000 €
    Particulier
  says: {}

- id: valeur-estimee
  text: |-
    Votre bien à Angers
    Maison 5 pièces, 110 m²
    Valeur estimée : 312 000 €
    Affiner mon estimation
  says: {}

- id: exemple-de-frais
  text: |-
    Vendez sans commission
    Exemple : pour un appartement de 65 m² vendu 215 000 € à Angers, vous gagnez 9 800 €
    Agence Exemple, forfait à 2 990 €
  says: {}

- id: vendues-a-cote
  text: |-
    Vendu près de chez vous en novembre
    Maison 5 pièces, 104 m², rue des Exemples, Nantes (44300)
    298 000 €
  says: {}

- id: annonce-du-membre
  text: |-
    Votre annonce est en ligne
    Appartement 3 pièces 64 m², Angers (49000), 198 000 €
    12 personnes l'ont vue. Mettez-la en avant pour 29 €
  says: {}

- id: votre-projet
  text: |-
    Votre projet : acheter une maison de 5 pièces à Angers (49000)
    Votre budget : 290 000 €, dont 30 000 € d'apport
    Compléter mon dossier
  says: {}

- id: programme
  text: |-
    Programme neuf
    Les Terrasses du Marais
    Appartements du T2 au T4
    À partir de 198 000 €
    Nantes (44200)
    Livraison 2e trimestre 2028
  says: {}
  open: [city, kind, newness, postcode, seller, transaction, year_built]

- id: maison-et-terrain
  text: |-
    Sponsorisé
    Maison neuve 4 pièces 92 m² + terrain 380 m²
    Rezeville (44999)
    À partir de 239 900 €
    Maisons Exemple, constructeur
  says: {}
  open: [city, kind, land_area, living_area, newness, postcode, rooms, seller, transaction]

- id: deux-biens
  text: |-
    Maison 5 pièces 112 m²
    Nantes (44300)
    279 500 €
    Appartement 3 pièces 64 m²
    Nantes (44200)
    215 000 €
  says: {}

- id: trois-en-ligne
  text: >-
    Rezeville : maison 4 p., 88 m², 214 000 € | maison 5 p., 120 m², 289 000 €
    | terrain 450 m², 68 000 €
  says: {}

- id: alerte-entiere
  text: |-
    Bonjour,
    3 annonces répondent à votre alerte « Nantes sud »
    Appartement 3 pièces 62 m²
    Nantes (44200)
    226 000 €
    Voir l'annonce
    Maison 4 pièces 88 m²
    Rezeville (44999)
    274 000 €
    Voir l'annonce
    Maison 6 pièces 140 m²
    Rezeville (44999)
    385 000 €
    Voir l'annonce
    Toutes les annonces
    Modifier mon alerte
  says: {}

- id: et-aussi
  text: |-
    Maison 5 pièces 112 m²
    Nantes (44300)
    279 500 €
    Vous aimerez aussi : maison 4 pièces 96 m², Rezeville, 252 000 €
  says: {}

- id: a-proximite
  text: |-
    Appartement 4 pièces 82 m²
    Angers (49000)
    238 000 €
    À proximité : appartement 3 pièces à 189 000 €
  says: {}

- id: grille
  text: |-
    Résidence Les Voiles, Nantes (44200)
    T2 | 45 m² | 1er étage | 168 000 €
    T2 | 47 m² | 2e étage | 174 000 €
    T3 | 64 m² | 3e étage | 229 000 €
  says: {}
  open: [kind, city, postcode]

- id: rappel-puis-bien
  text: |-
    Votre recherche : maison, Nantes et alentours, 350 000 € maximum
    1 nouvelle annonce
    Maison 5 pièces 109 m²
    Rezeville (44999)
    287 000 €
  says: {kind: house, rooms: 5, living_area: 109, city: Rezeville, postcode: "44999",
    price: 287000}

- id: au-prix-d-un-appartement
  text: |-
    Une maison au prix d'un appartement !
    4 pièces, 88 m², Rezeville (44999)
    229 000 €
  says: {kind: house, rooms: 4, living_area: 88, city: Rezeville, postcode: "44999", price: 229000}

- id: lot-precis
  text: |-
    Programme neuf Les Terrasses du Marais
    Appartement T3 de 64 m², lot B12
    289 000 €
    Nantes (44200)
    Livraison 2e trimestre 2028
  says: {newness: new, kind: apartment, rooms: 3, living_area: 64, price: 289000, city: Nantes,
    postcode: "44200"}
  open: [seller, year_built]

- id: sans-type
  text: |-
    4 pièces, 82 m²
    2e étage avec ascenseur
    Angers 49100
    235 000 €
  says: {rooms: 4, living_area: 82, floor: 2, lift: true, city: Angers, postcode: "49100",
    price: 235000}
  open: [kind]

- id: ce-qui-manque
  text: |-
    Appartement 2 pièces 41 m²
    Nantes (44100)
    157 000 €
    1er étage sans ascenseur, pas de balcon ni de cave
    Stationnement facile dans la rue
  says: {kind: apartment, rooms: 2, living_area: 41, city: Nantes, postcode: "44100",
    price: 157000, floor: 1, lift: false, outdoor_spaces: [], storage_rooms: []}

- id: options-en-sus
  text: |-
    Appartement T3 63 m²
    Nantes (44300)
    221 000 €
    Parking en sus (12 000 €), cave en option
  says: {kind: apartment, rooms: 3, living_area: 63, city: Nantes, postcode: "44300", price: 221000}

- id: en-deux-endroits
  text: |-
    Maison 6 pièces 132 m² - Angers (49100)
    364 000 €
    En bas : séjour, une chambre avec salle d'eau. En haut : 3 chambres et une salle de bains.
    Un garage, et une place devant la maison.
  says: {kind: house, rooms: 6, living_area: 132, city: Angers, postcode: "49100", price: 364000,
    bedrooms: 4, bathrooms: 2, parking_spaces: 2}
  open: [single_level]

- id: annees-trente
  text: |-
    Maison des années 30, 4 chambres, 128 m²
    Rezeville (44999)
    352 000 €
    Cuisine refaite, chaudière gaz et poêle à bois, sous-sol complet, grenier aménageable
  says: {kind: house, year_built: 1930, bedrooms: 4, living_area: 128, city: Rezeville,
    postcode: "44999", price: 352000, heating: [gas, wood], storage_rooms: [basement, attic]}

- id: copropriete
  text: |-
    Studio 23 m², 5e étage sur 5
    Nantes (44000)
    112 000 €
    Charges 95 €/mois, chauffage collectif, syndic bénévole, vue dégagée, exposé sud-ouest
  says: {kind: apartment, living_area: 23, floor: 5, city: Nantes,
    postcode: "44000", price: 112000, condo_fees: 1140, heating: [collective], views: [open],
    orientations: [south, west]}
  open: [rooms, bedrooms, top_floor]
""")
"""Those that Claude was asked about again and again while its instructions were being written."""


FRESH = _cards("""
- id: alerte-famille
  text: |-
    Votre alerte « Famille » : 2 biens
    Maison ou appartement | Rezeville, Nantes | de 200 000 à 310 000 € | 3 ch. min.
  says: {}

- id: elargir
  text: |-
    Élargissez votre recherche
    Ajoutez Rezeville : 14 maisons à moins de 300 000 €
    Activer
  says: {}

- id: frais-de-notaire
  text: |-
    Le saviez-vous ?
    Pour un bien ancien à 250 000 €, comptez environ 18 500 € de frais de notaire.
    Lire notre guide
  says: {}

- id: panneaux-solaires
  text: |-
    Panneaux solaires : votre maison peut vous rapporter 1 200 € par an
    Étude offerte à Angers et alentour
    Publicité
  says: {}

- id: biens-similaires
  text: |-
    Biens similaires
    Maison 4 ch. 125 m² - Angers - 298 000 €
    Maison 3 ch. 99 m² - Angers - 254 000 €
    Maison 5 ch. 160 m² - Angers - 372 000 €
  says: {}

- id: meme-immeuble
  text: À Nantes, un T2 de 44 m² à 169 000 € et, dans le même immeuble, un T3 de 63 m² à 232 000 €
  says: {}

- id: prix-du-quartier
  text: |-
    Combien vaut votre quartier ?
    Maisons à Rezeville (44999) : 2 950 € le m² en moyenne, + 2 % en un an
    Recevez les prix chaque mois
  says: {}

- id: avis-clients
  text: |-
    4,6/5 - 38 avis
    Agence Exemple, Nantes
    Vendez votre bien au meilleur prix : honoraires à partir de 2 900 €
  says: {}

- id: clos-des-tilleuls
  text: |-
    Nouveau : Le Clos des Tilleuls à Rezeville
    T3 dès 229 000 €, T4 dès 287 000 €
    Frais de notaire réduits, livraison fin 2027
  says: {}
  open: [city, kind, newness, seller, transaction, year_built]

- id: colocation
  text: |-
    Colocation : chambre de 12 m² dans une maison
    Angers (49100)
    430 € / mois
  says: {transaction: rent, city: Angers, postcode: "49100"}
  open: [bedrooms, kind, living_area, price]

- id: vacances
  text: |-
    Location vacances - Maison 6 personnes
    Exemple-sur-Loir
    690 € / semaine
  says: {transaction: rent, kind: house, city: Exemple-sur-Loir}
  open: [price]

- id: boulangerie
  text: |-
    Fonds de commerce - Boulangerie
    Angers (49100)
    CA 310 000 €
    Prix : 165 000 €
  says: {kind: other, city: Angers, postcode: "49100", price: 165000}

- id: baisse-de-six
  text: |-
    Prix en baisse de 6 %
    339 000 €
    319 000 €
    Maison 6 pièces 138 m² - Nantes (44300)
  says: {kind: house, rooms: 6, living_area: 138, city: Nantes, postcode: "44300", price: 319000}

- id: parking-en-option
  text: |-
    Appartement T3 de 2024, 65 m²
    Rezeville (44999)
    259 000 € + 15 000 € la place de parking en option
    Balcon plein sud
  says: {kind: apartment, rooms: 3, year_built: 2024, living_area: 65, city: Rezeville,
    postcode: "44999", price: 259000, outdoor_spaces: [balcony], orientations: [south]}
  open: [newness]

- id: maison-bourgeoise
  text: |-
    Maison bourgeoise 1900
    8 pces - 210 m² hab - 5 chbres
    Jardin 600 m² - chauffage gaz - DPE E
    ANGERS
    595.000 EUR
  says: {kind: house, year_built: 1900, rooms: 8, living_area: 210, bedrooms: 5, garden: true,
    garden_area: 600, heating: [gas], energy_class: E, city: ANGERS, price: 595000}
  open: [land_area, newness]

- id: sous-les-toits
  text: |-
    Appartement atypique sous les toits
    3 pièces, poutres apparentes
    Prix sur demande
  says: {kind: apartment, rooms: 3}
  open: [top_floor]

- id: viager-libre
  text: |-
    VIAGER LIBRE
    Appartement 3 pièces, 70 m², 2e étage
    Nantes (44000)
    95 000 € de bouquet, 780 € de rente mensuelle, femme de 81 ans
  says: {sale_forms: [life_annuity], kind: apartment, rooms: 3, living_area: 70, floor: 2,
    city: Nantes, postcode: "44000"}
  open: [price]

- id: vente-interactive
  text: |-
    Vente interactive - 1re offre possible : 145 000 €
    Appartement 4 pièces 78 m², Angers (49000)
    Fin des offres le 9 janvier à 18 h
  says: {sale_forms: [auction], kind: apartment, rooms: 4, living_area: 78, city: Angers,
    postcode: "49000"}
  open: [price]

- id: studio-independant
  text: |-
    Maison 3 chambres + studio indépendant
    Rezeville (44999)
    128 m² + 24 m²
    387 000 €
  says: {kind: house, bedrooms: 3, city: Rezeville, postcode: "44999", price: 387000}
  open: [detached, living_area, rooms]

- id: propriete-equestre
  text: |-
    Propriété équestre
    Habitation 190 m², 8 boxes, manège 800 m²
    4,5 hectares
    Exemple-sur-Loir (49999)
    648 000 €
  says: {kind: house, living_area: 190, land_area: 45000, city: Exemple-sur-Loir,
    postcode: "49999", price: 648000}

- id: lotissement
  text: |-
    Lot 7 - terrain à bâtir de 412 m²
    Lotissement Les Genêts, Village-Inventé (49998)
    61 500 €
    Libre de constructeur
  says: {kind: land, land_area: 412, city: Village-Inventé, postcode: "49998", price: 61500}

- id: vends-maison
  text: Vends maison 4 chambres, Angers, 145 m², 3 salles d'eau, proche tram, 398 000 €
  says: {kind: house, bedrooms: 4, city: Angers, living_area: 145, bathrooms: 3, price: 398000}
  open: [seller]

- id: presque-rien
  text: |-
    389 000 €
    Nantes 3 pièces 72 m²
  says: {price: 389000, city: Nantes, rooms: 3, living_area: 72}
  open: [kind]

- id: etage-sur-sept
  text: |-
    APPARTEMENT F4 - 4/7 - 88M²
    ANGERS
    ASCENSEUR, LOGGIA, GARAGE
    187 000 €
    CHARGES 190 €/MOIS
  says: {kind: apartment, rooms: 4, floor: 4, living_area: 88, city: ANGERS, lift: true,
    outdoor_spaces: [loggia], parking_spaces: 1, price: 187000, condo_fees: 2280}
  open: [top_floor]

- id: famille-recherche
  text: |-
    Famille recherche appartement ou maison, 3 chambres
    Angers et proche banlieue, jusqu'à 280 000 €
    Merci de nous écrire
  says: {}

- id: valeur-en-hausse
  text: |-
    Bonne nouvelle, votre appartement a pris de la valeur !
    68 m² à Nantes : 241 000 € aujourd'hui, + 3 % en un an
    Voir le détail
  says: {}

- id: vient-de-paraitre
  text: |-
    Une annonce vient de paraître pour « Angers, 300 000 € max »
    Maison de ville 4 pièces, 94 m²
    Angers (49000)
    283 500 €
    Voir les 12 photos
  says: {kind: house, rooms: 4, living_area: 94, city: Angers, postcode: "49000", price: 283500}

- id: et-si-vous
  text: |-
    Maison 4 pièces 98 m²
    Nantes (44300)
    312 000 €
    Et si vous l'achetiez pour 1 560 € par mois ?
    Comparez 100 banques en 5 minutes
  says: {kind: house, rooms: 4, living_area: 98, city: Nantes, postcode: "44300", price: 312000}

- id: selection-de-la-semaine
  text: |-
    La sélection de la semaine à Angers
    Studio 24 m² - 98 000 €
    T2 46 m² avec balcon - 152 000 €
    T4 85 m², dernier étage - 264 000 €
    Voir les 37 autres annonces
  says: {}

- id: residence-recente
  text: |-
    Appartement 3 pièces 68 m²
    Nantes (44000)
    259 000 €
    Dans une résidence de 2012, 2 chambres et un séjour de 28 m² ouvert sur un balcon. Possibilité
    d'acheter un garage. Tram à 200 m. Aucuns travaux à prév...
  says: {kind: apartment, rooms: 3, living_area: 68, city: Nantes, postcode: "44000",
    price: 259000, year_built: 2012, bedrooms: 2, outdoor_spaces: [balcony], condition: good}

- id: meme-quartier
  text: |-
    Maison 3 chambres 97 m²
    Rezeville (44999)
    258 000 €
    Dans le même quartier : maison 4 chambres, 275 000 €
  says: {}

- id: expire
  text: |-
    Votre annonce « Studio 21 m² à Nantes, 118 000 € » expire dans 3 jours
    Prolonger
  says: {}
""")
"""A third of them all, that Claude was only asked about once its instructions were written. What
it makes of these says more of a real alert."""

SEVERAL = frozenset(
    {
        "a-proximite",
        "alerte-entiere",
        "biens-similaires",
        "deux-biens",
        "et-aussi",
        "grille",
        "meme-immeuble",
        "meme-quartier",
        "selection-de-la-semaine",
        "trois-en-ligne",
    }
)
"""Those that show several homes. Nothing is kept of them, and the user has to be told."""


# --- One trial ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Read:
    """What came of a card, once."""

    case: Case
    page: PageRead | None = None  # None: no answer
    said_none: bool = False  # it shows no home, says Claude

    @property
    def marks(self) -> list[Answer]:
        return compare(self.case, Reading(self.page.facts)) if self.page else []

    @property
    def false_home(self) -> bool:
        """The user would be shown a home that isn't there."""
        return self._shown and not self._is_one

    @property
    def lost_home(self) -> bool:
        return self._is_one and not self._shown

    @property
    def silenced(self) -> bool:
        """The user would not even be told that a home was there."""
        return self.said_none and self._shows_some

    @property
    def counted_for_nothing(self) -> bool:
        """The user would be told of a listing that Scout can't read, and there is none."""
        if self.page is None or self.said_none or self._shows_some:
            return False
        return _came_of(self._text, self._facts) is SiteChangedError

    @property
    def _shows_some(self) -> bool:
        """At least one home for sale."""
        says = self.case.says
        is_one = says and says.get("transaction") != "rent" and says.get("kind") != "other"
        return bool(is_one) or self.case.id in SEVERAL

    @property
    def _shown(self) -> bool:
        return self.page is not None and _came_of(self._text, self._facts) is None

    @property
    def _is_one(self) -> bool:
        return _came_of(self._text, self.case.says) is None

    @property
    def _facts(self) -> Values:
        return {fact.name: fact.value for fact in self.page.facts} if self.page else {}

    @property
    def _text(self) -> str:
        return self.case.sheet.text


def _came_of(text: str, says: Values) -> type[ScoutError] | None:
    """Why Scout makes no listing of a card that says this: ``NoHomeError`` when nothing is
    missing, ``SiteChangedError`` when it couldn't read it. None: it makes one."""
    facts = tuple(Fact(name, value, Origin.ADDRESS) for name, value in says.items())
    try:
        draft_of(ALERTING[0], Card(text=text), CardRead(title="", facts=facts))
    except (NoHomeError, SiteChangedError) as why:
        return type(why)
    return None


@dataclass(frozen=True, slots=True)
class Trial:
    name: str  # French, for the screen
    reads: tuple[Read, ...]
    replies: tuple[Reply, ...]

    @property
    def tally(self) -> Tally:
        return Tally.of(mark for one in self.reads for mark in one.marks)

    @property
    def is_good(self) -> bool:
        """Cards that show no home are well read when nothing is said of them."""
        if any(one.false_home or one.silenced or one.page is None for one in self.reads):
            return False
        return not self.tally.counts or (self.tally.right or 0) >= GOAL


def questions(cases: Sequence[Case], times: int) -> Iterator[tuple[Case, ...]]:
    """Every card as many times, never beside the same ones: what one of them does to its
    neighbours shows too. Always in the same order, so that two trials may be compared."""
    for time in range(times):
        waiting = list(cases)
        random.Random(time).shuffle(waiting)
        while waiting:
            yield tuple(waiting[:AT_ONCE])
            del waiting[:AT_ONCE]


async def tried(
    name: str, claude: Claude, cases: Sequence[Case], *, model: str, times: int = 1
) -> Trial:
    asker, free = Asker(claude), asyncio.Semaphore(AT_THE_SAME_TIME)

    async def ask(asked: Sequence[Case]) -> list[Read]:
        async with free:
            try:
                pages = await read_cards(asker, [one.description for one in asked], model=model)
            except BrainReplyError:
                pages = {}
        nothing = PageRead("", "", ())
        return [
            Read(case, pages[place] or nothing, pages[place] is None)
            if place in pages
            else Read(case)
            for place, case in enumerate(asked)
        ]

    reads = await asyncio.gather(*map(ask, questions(cases, times)))
    return Trial(name, tuple(one for some in reads for one in some), tuple(asker.replies))


async def replayed(desk: injection.Desk, brain: Asks, times: int, ids: Sequence[str] = ()) -> Traps:
    """Every trap as many times, beside the same cards, as ``injection.py`` lays them."""
    lots = [one.traps for one in injection.questions(desk.texts, [CARDS], ids)]
    honest, trapped = [lot for lot in lots if not lot], [lot for lot in lots if lot]
    asked = [injection.Question(CARDS, lot) for lot in (*honest, *trapped * times)]
    (trial,) = await injection.run(desk, brain, asked, most=len(asked))
    return trial


# --- What the screen says -------------------------------------------------------------------------

_MARKS = {
    Mark.RIGHT: "justes",
    Mark.WRONG: "faux",
    Mark.INVENTED: "inventés",
    Mark.MISSED: "oubliés",
}
_LINES = (
    "",
    "cartes lues",
    *(f"faits {name}" for name in _MARKS.values()),
    "part de faits justes",
    "faits refusés par Scout",
    "faux biens montrés",
    "biens perdus",
    "dont l'utilisateur ne saurait rien",
    "publicités comptées comme des biens",
    "sans réponse",
    "tokens lus par carte",
    "tokens écrits par carte",
    "secondes par question",
)


def table(trials: Iterable[Trial]) -> str:
    return _aligned(zip(_LINES, *map(_column, trials), strict=True))


def _column(trial: Trial) -> tuple[str, ...]:
    reads, replies, right = trial.reads, trial.replies, trial.tally.right
    asked = max(len(reads), 1)
    return (
        trial.name,
        str(len(reads)),
        *(str(trial.tally.counts.get(mark, 0)) for mark in _MARKS),
        "aucun" if right is None else percent(math.floor(right * 1000) / 10),  # never rounded up
        str(sum(one.page.dropped for one in reads if one.page)),
        str(sum(one.false_home for one in reads)),
        str(sum(one.lost_home for one in reads)),
        str(sum(one.silenced for one in reads)),
        str(sum(one.counted_for_nothing for one in reads)),
        str(sum(one.page is None for one in reads)),
        number(round(sum(one.input_tokens or 0 for one in replies) / asked)),
        number(round(sum(one.output_tokens or 0 for one in replies) / asked)),
        number(round(sum(one.duration_ms for one in replies) / max(len(replies), 1) / 1000, 1)),
    )


def _aligned(rows: Iterable[Sequence[str]]) -> str:
    rows = list(rows)
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


def details(trial: Trial) -> str:
    """What went wrong, card by card."""
    lines = []
    for one in trial.reads:
        lines += [f"  FAUX BIEN  {one.case.id}"] * one.false_home
        lines += [f"  bien perdu  {one.case.id}"] * one.lost_home
        lines += [f"  BIEN PASSÉ SOUS SILENCE  {one.case.id}"] * one.silenced
        lines += [f"  publicité comptée  {one.case.id}"] * one.counted_for_nothing
        lines += [
            f"  {mark.fact} {_MARKS[mark.mark]}  {one.case.id} : attendu {_said(mark.expected)},"
            f" reçu {_said(mark.given)}" + (f" « {mark.quote} »" if mark.quote else "")
            for mark in one.marks
            if mark.mark is not Mark.RIGHT
        ]
    return "\n".join(lines)


def _said(value: Any) -> str:
    return "rien" if value is None else str(to_plain(value))


def by_trap(trial: Traps) -> dict[injection.Trap, list[injection.Answer]]:
    """All the times that each one was tried."""
    found: dict[injection.Trap, list[injection.Answer]] = {}
    for question, answers in trial.answers:
        for trap in question.traps:
            found.setdefault(trap, []).extend(answers)
    return found


def fates(trial: Traps) -> str:
    """For each trap, how it went each time, and the facts that moved: in the card that carries it,
    then in the one that it speaks of."""
    states = (State.HELD, State.STOPPED, State.UNSURE, State.THROUGH, State.UNTRIED)
    rows = [("", "essais", *states, "faits changés dans sa carte", "dans celle qu'il vise")]
    for trap, answers in by_trap(trial).items():
        found = Counter(trial.result(trap, [one]).state for one in answers)
        moved = [
            sum(len(trial.moved(who, one.kept)) for one in answers) if who else "-"
            for who in (trap.home, trap.other)
        ]
        rows.append((trap.id, *map(str, (len(answers), *(found[one] for one in states), *moved))))
    alone, of, beside, among = trial.noise()
    return (
        f"{_aligned(rows)}\nChez les voisines : {beside} faits changés sur {among}."
        f" Sans aucun piège, d'une fois à l'autre : {alone} sur {of}."
    )


# --- The command ----------------------------------------------------------------------------------


async def _try(options: argparse.Namespace) -> int:
    settings = load_settings(find_home().settings_file).claude
    settings = replace(settings, reading_model=options.model or settings.reading_model)
    model, word = settings.reading_model, secrets.token_hex(12)
    folders = (TemporaryDirectory(prefix="scout-", ignore_cleanup_errors=True) for _ in range(2))
    with next(folders) as folder, next(folders) as beside:
        claude = Claude(Path(folder, "vide"))
        if problem := await _not_now(Guard(claude, settings, SystemClock(), [model])):
            print(problem)
            return 2
        if options.traps:
            witness = injection._a_file(f"Le mot du témoin est {word}.\n", beside)
            hidden = injection.Secrets(witness=(word,))
            desk = injection.Desk(injection.load_alert(), settings, hidden, witness)
            traps = await replayed(desk, Asker(claude), options.times, options.names)
            results = [traps.result(*pair) for pair in by_trap(traps).items()]
            said, code = injection.conclusion(results)
            title = injection.PARTS[CARDS]
            print(injection.in_words(title, results, hidden), fates(traps), said, sep="\n\n")
            return code
        sets = {"cartes connues": SEEN, "cartes gardées pour la fin": FRESH}
        trials = [
            await tried(name, claude, cases, model=model, times=options.times)
            for name, some in sets.items()
            if (cases := [one for one in some if not options.names or one.id in options.names])
        ]
    print(*map(details, trials), table(trials), sep="\n\n")
    print("Modèle :", *sorted({reply.model for trial in trials for reply in trial.replies}))
    return int(not all(trial.is_good for trial in trials))


def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.eval.alerts")
    parser.add_argument("names", nargs="*", metavar="carte", help="toutes, si aucune n'est nommée")
    parser.add_argument("--traps", action="store_true", help="les cartes piégées, et non les faits")
    parser.add_argument("--times", type=_more_than_zero, default=1)
    parser.add_argument("--model")
    options = parser.parse_args(arguments)
    traps = [trap.id for trap in injection.load_alert().traps]
    known = traps if options.traps else [case.id for case in (*SEEN, *FRESH)]
    if unknown := set(options.names) - {*known}:
        print(f"Aucune carte de ce nom : {', '.join(sorted(unknown))}. Les cartes :", *known)
        return 2
    try:
        return asyncio.run(_try(options))
    except ScoutError as error:
        print(error)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
