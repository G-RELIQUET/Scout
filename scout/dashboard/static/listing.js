/** One property: first what helps to decide, then all that Scout knows of it.
 *
 * On the server, the choice and the note are one thing: `decision`. They are sent one request
 * after the other. What is typed stays in this browser until the server has it: see `draft`. */

import {
  api, asked, attempt, button, clock, count, dated, drawing, euros, fill, h, icon, link, number,
  once, onOthers, outside, path, percent, problem, reload, start, tellOthers, write,
} from "/static/base.js";
import {
  beats, cameFrom, draft, estateAddress, figures, heartOf, lowered, mainReasons, meets, named,
  origin, photo, price, queue, reasonList, REFUSALS, sign, stepField, troubles, whereItIs,
} from "/static/estate.js";

const VERDICTS = {
  kept: ["met", "Scout vous la propose"],
  to_check: ["unknown", "Scout hésite"],
  discarded: ["not_met", "Scout l'écarte"],
};
const USUAL = "champ de l'annonce"; // where most facts come from

const id = Number(asked("id"));
const list = cameFrom();
const BACK = { "/carte": "Retour à la carte", "/suivi": "Retour au suivi", "/baisses": "Retour aux baisses de prix", "/ajouter": "Retour à vos envois" };

function goBack(kind) {
  const href = list ?? (decision ? "/suivi" : "/");
  const words = BACK[href.split("?")[0]] ?? "Retour aux nouveautés";
  return link(href, [icon("left"), words], kind);
}

// Back from another page, a browser may bring this one back as it was: too old.
addEventListener("pageshow", (event) => event.persisted && location.reload());

async function render(main) {
  const search_id = new URLSearchParams(list?.split("?")[1]).get("search");
  let page;
  try {
    page = await api(path(`/estates/${id}`, { search_id }));
  } catch (error) {
    if (![404, 422].includes(error.status)) throw error;
    return fill(main, nowhere());
  }
  const { card, listings, facts, missing, apart, around, bargain } = page;
  if (card.id !== id) return moveTo(card);
  const first = card.verdict; // of the search that the user comes from
  const verdicts = [first, ...page.verdicts.filter((one) => one.search_id !== first?.search_id)];
  const photos = [...new Set(listings.flatMap((one) => one.photos))];
  const several = listings.length > 1;
  document.title = `${named(card)} · Scout`;
  decision = card.decision;
  drawer = card.drawer;
  note.value = typed.get() ?? decision?.note ?? "";

  const side = h("div", { class: "side" });
  const measure = () => side.style.setProperty("--tall", `${side.offsetHeight}px`);
  new ResizeObserver(measure).observe(side); // see listing.css
  fill(main,
    goBack("small back"),
    h("div", { class: "sheet" },
      withHeart(album(photos, card), card),
      fill(side,
        h("div", { class: "stack" },
          h("h1", {}, card.title),
          price(card),
          figures(card),
          h("div", { class: "small soft" }, listings.map(moves), h("p", {}, origin(card))),
          first && inShort(first, page.verdicts.length > 1),
          page.outside && h("div", { class: "verdict" },
            h("p", {}, "Hors de votre recherche"), h("p", {}, page.outside)),
        ),
        choice,
        place,
        h("div", { class: "stack" }, wayOut(listings[0]), several && toTheOthers(listings)),
        h("div", { class: "field" },
          h("label", { for: "note" }, "Votre note"), note, noteState, noteTrouble),
      ),
      h("div", { class: "body" },
        verdicts.filter(Boolean).map((one, rank, all) => why(one, all.length > 1, rank > 0)),
        bargain && toNegotiate(bargain),
        aroundIt(around, card),
        together(listings, apart),
        allFacts(facts, listings),
        // Before Scout has read the page, it may well say it.
        card.opened && !card.unreadable && missing.length > 0 && toAsk(missing),
        descriptions(listings),
        goBack(),
      ),
    ),
  );
  showChoice();
  showNote();
  saveNote(); // typed the last time, and not sent since
  if (location.hash === "#note") note.focus();
}

/** Its listings were put with those of another property since this address was kept: that one has
 *  it all. What was typed here goes there, after the note that it may have already. */
function moveTo({ id: home, decision }) {
  const [here, there] = [draft(id), draft(home)];
  const [text, note] = [here.get(), there.get() ?? decision?.note ?? ""];
  if (text) there.set(text.includes(note) ? text : `${note}\n${text}`);
  here.clear();
  location.replace(estateAddress(home));
}

const nowhere = () =>
  h("div", { class: "empty" },
    drawing("sign"),
    h("h1", {}, "Bien introuvable"),
    h("p", { class: "soft" }, "Scout ne l'a plus, ou l'adresse de cette page est incomplète."),
    goBack("main"),
  );

// --- What helps to decide ---

/** One photo at a time. The next one is fetched ahead. Some sites only let theirs show on
 *  their own pages: Scout knows how many there are. */
function album(addresses, { kind, photo_count }) {
  if (!addresses.length) {
    const there = photo_count > 0
      && h("p", { class: "small soft" }, `${count(photo_count, "photo")} à voir sur le site`);
    return h("div", { class: "album none" }, photo(null, kind), there);
  }
  const total = addresses.length;
  const frames = [];
  const frame = (index) => (frames[index] ??= framed(addresses[index], kind, index + 1, total));
  const place = h("p", { class: "figure", role: "status" });
  const stage = h("div");
  /** Almost of the shape of its frame, a photo fills it: else two thin bars would show. */
  const fit = () => {
    const [{ offsetWidth, offsetHeight }, image] = [stage, stage.querySelector("img")];
    if (!image?.naturalWidth) return;
    const shapes = [image.naturalWidth / image.naturalHeight, offsetWidth / offsetHeight];
    image.classList.toggle("fills", Math.min(...shapes) / Math.max(...shapes) > 7 / 8);
  };
  stage.addEventListener("load", fit, true); // of the image: this event does not bubble
  new ResizeObserver(fit).observe(stage);
  let at = 0;
  const turn = (by) => {
    at = (at + by + total) % total;
    fill(stage, frame(at));
    fit();
    fill(place, `${at + 1} sur ${total}`);
    frame((at + 1) % total);
  };
  const arrow = (name, by, label) =>
    button(null, icon(name), () => turn(by), { "aria-label": label });
  const keys = { ArrowLeft: -1, ArrowRight: 1 };
  const press = (event) => {
    const other = event.altKey || event.ctrlKey || event.metaKey || event.shiftKey;
    if (other || !keys[event.key]) return;
    event.preventDefault();
    turn(keys[event.key]);
  };
  turn(0);
  if (total === 1) {
    const others = photo_count > 1
      && h("p", { class: "small soft" }, `${count(photo_count, "photo")} sur le site`);
    return h("div", { class: "album" }, stage, others);
  }
  const about = { class: "album", role: "group", "aria-label": "Photos", tabindex: -1 };
  return h("div", { ...about, onkeydown: press },
    stage,
    h("div", { class: "turn" },
      arrow("left", -1, "Photo précédente"), place, arrow("right", 1, "Photo suivante")),
  );
}

function framed(address, kind, rank, total) {
  const frame = photo(address, kind, { eager: true });
  const image = frame.querySelector("img");
  image.alt = `Photo ${rank} sur ${total}`;
  image.addEventListener("error", () => frame.append(h("p", {}, "Cette photo ne s'affiche pas.")));
  return frame;
}

/** « Vu à 325 000 € le 7 décembre, puis à 312 000 € hier. » Only when the price moved. */
function moves({ prices, source }, _, { length }) {
  if (prices.length < 2) return null;
  const seen = prices.map((one) => `${euros(one.price)} ${dated(one.seen_at)}`);
  return h("p", {}, `${length > 1 ? `${source} : vu` : "Vu"} à ${seen.join(", puis à ")}.`);
}

function inShort(verdict, several) {
  const [finding, words] = VERDICTS[verdict.outcome];
  return h("div", { class: "verdict", data: { outcome: verdict.outcome } },
    h("p", {}, sign(finding), words, several && ` pour « ${verdict.search} »`),
    inWords(verdict),
    reasonList(mainReasons(verdict)),
  );
}

/** How much of the search it meets, then what Claude thinks of it. */
const inWords = ({ score, summary }) => [
  score !== null && h("p", {}, meets(score)),
  summary && h("p", {}, summary),
  summary && h("p", { class: "small soft" }, "Résumé écrit par Claude d'après l'annonce."),
];

const wayOut = ({ source, url, channel }) =>
  !url ? h("p", { class: "small soft" }, WITHOUT_A_LINK[channel])
    : h("a", { class: "button", ...outside(url) },
      icon("out"),
      h("span", {}, `Voir l'annonce sur ${source}`, h("small", {}, " dans un nouvel onglet")),
    );
/** An alert or a pasted text may come so. A site and the extension always give the address. */
const WITHOUT_A_LINK = {
  mail: "Pour voir l'annonce, ouvrez l'e-mail de l'alerte : Scout n'en a pas le lien.",
  paste: "Pour voir l'annonce, retrouvez-la sur son site : vous l'avez collée sans son lien.",
};

/** The first one is where the home costs the least. */
const toTheOthers = ({ length }) =>
  h("a", { class: "small", href: "#together" },
    length > 2 ? `Comparer avec les ${length - 1} autres annonces` : "Comparer avec l'autre annonce");

// --- The choice ---

let decision = null; // on the server: { choice, reason, note, loved }, null when not sorted yet
let wish; // the last choice asked for, null to sort again. Undefined once the server has it
let heart = null; // on the photo
let drawer = null; // where it waits to be sorted, or would

// Closed at once, this page is not there for the answer: the other tabs hear of its note now.
// Before `queue`, which has the last word when a choice is on its way too.
addEventListener("pagehide", () => {
  if (decision && typed.get() !== null) tellOthers({ id, wanted: decision, note: typed.get() });
});
const inTurn = queue();

/** Sends the whole decision, with the note when it was typed since. Null: back to sort. */
async function save(wanted) {
  const address = `/estates/${id}/decision`;
  const text = typed.get();
  if (wanted) {
    const { choice, reason, loved } = wanted;
    const body = { choice, reason, loved, note: text ?? undefined };
    decision = await api(address, { method: "PUT", body, keepalive: true });
    if (text !== null) savedAt = new Date();
    if (typed.get() === text) typed.clear(); // else more was typed meanwhile
  } else {
    if (decision?.note) typed.set(text ?? decision.note); // forgotten there
    await api(address, { method: "DELETE", keepalive: true });
    decision = null;
  }
  const { choice, reason, loved, note } = decision ?? {};
  tellOthers({ id, wanted: choice ? { choice, reason, loved } : null, note });
  if (decision && decision.id !== id) moveTo({ id: decision.id, decision });
}

// Sorted in another tab of the browser, or its note written there. This page may stay open for
// hours: it must not send again what is no longer true.
onOthers((news) => {
  if (news.id !== id) return;
  decision = news.wanted && { ...news.wanted, note: news.note };
  put(typed.get() ?? news.note ?? "");
  showChoice();
  if (decision) fill(place); // what was said of the heart may be over
});

async function decide(button, wanted) {
  const leave = () => { // this page won't be there for the answer: the other tabs hear of it now
    save(wanted).catch(() => {});
    tellOthers({ id, wanted, note: typed.get() ?? decision?.note });
  };
  wish = wanted;
  showHeart();
  const done = await attempt(button, () => inTurn(() => save(wanted), id, leave));
  if (wish === wanted) wish = undefined; // else another click came since
  showChoice();
  showNote();
  return done;
}

function withHeart(album, card) {
  heart = heartOf(card, async () => {
    const loved = !wished()?.loved;
    if (await keepOn({ loved })) fill(place, beats(loved));
  });
  album.append(heart);
  return album;
}

/** What the user has chosen, whether the server has it already or not. */
const wished = () => (wish === undefined ? decision : wish);

/** A step goes with the heart, and a heart with the step: `next` changes one of them. */
const keepOn = (next) => {
  const { choice, loved = false } = wished() ?? {};
  return decide(null, { choice: choice ?? "to_contact", loved, ...next });
};

/** A property that was discarded has none: it has to be kept first. */
function showHeart() {
  if (!heart) return; // the page is not drawn yet
  heart.hidden = wished()?.choice === "discarded";
  heart.beat(wished()?.loved);
}

const about = { class: "choice", role: "group", "aria-label": "Votre choix", tabindex: -1 };
const choice = h("div", about);
const place = h("p", { class: "small soft", role: "status" });

/** To sort, kept or discarded: each has its own actions. */
const ACTIONS = {
  open: () => [keep(), action(null, "not_met", "Écarter", { choice: "discarded" })],
  kept: () => [
    h("div", { class: "spread" }, h("p", { tabindex: -1 }, icon("met"), "Gardé"), back()),
    stepField("Étape", decision.choice, ({ target }) => keepOn({ choice: target.value })),
  ],
  discarded: () => [
    h("div", { class: "spread" },
      h("p", { tabindex: -1 }, icon("not_met"), "Écarté. Pourquoi ?"), back()),
    h("div", { class: "why", role: "group", "aria-label": "Raison, si vous voulez" },
      Object.entries(REFUSALS).map(([reason, words]) =>
        button("small", words, once((event) => explain(event.currentTarget, reason)),
          { data: { reason } }),
      ),
    ),
    keep(),
  ],
};
const action = (kind, name, words, wanted) =>
  button(kind, [icon(name), words], (event) => decide(event.currentTarget, wanted));
const keep = () => action("keep", "met", "Garder", { choice: "to_contact" });
const back = () => action("small", "undo", "Remettre à trier", null);
const explain = (button, reason) =>
  decide(button, { choice: "discarded", reason: decision.reason === reason ? null : reason });

/** The focus goes to what the choice is now, never to a button that a second press would push. */
function showChoice() {
  const kind = decision ? (decision.choice === "discarded" ? "discarded" : "kept") : "open";
  const before = choice.dataset.kind;
  if (before !== kind) {
    const inside = choice.contains(document.activeElement);
    choice.dataset.kind = kind;
    fill(choice, ACTIONS[kind]());
    if (inside) (choice.querySelector("[tabindex]") ?? choice).focus();
  }
  showHeart();
  const known = drawer && !before; // the user comes from there
  if (before !== kind) fill(place, kind === "open" && !known && whereItIs(drawer));
  const step = choice.querySelector("select");
  if (step) step.value = decision.choice;
  for (const one of choice.querySelectorAll("[data-reason]")) {
    one.setAttribute("aria-pressed", one.dataset.reason === decision.reason);
  }
}

// --- The note ---

/** What the server does not have yet. Before the property is sorted, it goes with the choice,
 *  made here or in the list. */
const typed = draft(id);
const noteState = h("p", { class: "hint", id: "note-state", role: "status" });
const field = { id: "note", maxlength: 5000, "aria-describedby": noteState.id };
const note = h("textarea", { ...field, oninput: typing, onblur: saveNote });
const noteTrouble = h("div");
let savedAt = null;
let soon = null;

function typing() {
  typed.set(note.value);
  clearTimeout(soon);
  soon = setTimeout(saveNote, 800);
  showNote();
}

/** What was written elsewhere. */
function put(text) {
  if (note.value !== text) note.value = text;
  showNote();
}
typed.watch(put);

/** Soon after the last key, and when the user leaves the field or the page. */
async function saveNote() {
  clearTimeout(soon);
  let trouble = null;
  try {
    await inTurn(() => decision && typed.get() !== null && save(decision));
  } catch (error) {
    trouble = problem(error, saveAgain);
  }
  // The same one comes back at each key: it stays as it is, and is not said again.
  if ((trouble?.textContent ?? "") !== noteTrouble.textContent) {
    if (noteTrouble.contains(document.activeElement)) note.focus();
    fill(noteTrouble, trouble);
    // It would show below the window, under the hands of who is writing.
    if (trouble && document.activeElement === note) {
      noteTrouble.scrollIntoView({ block: "nearest" });
    }
  }
  showNote();
}

function saveAgain() {
  note.focus();
  fill(noteTrouble);
  saveNote();
}

// When the user leaves the page, and when they come back to it: another tab may have been closed
// before it knew that its note was saved.
document.addEventListener("visibilitychange", saveNote);

function showNote() {
  let words = "Elle s'enregistre toute seule.";
  if (savedAt) words = `Enregistrée à ${clock(savedAt)}.`;
  if (!decision) {
    words = "Elle sera enregistrée quand vous aurez gardé ou écarté ce bien."
      + (note.value ? " D'ici là, elle reste dans ce navigateur." : "");
  }
  // Hidden while the server does not have the last words, and only said when it changes.
  noteState.toggleAttribute("data-late", Boolean(decision) && typed.get() !== null);
  write(noteState, words);
}

// --- Around it ---

let drawn = null; // the small map on the screen

/** Where it is, its price beside past sales, what the State knows of the risks. The map comes
 *  after the rest, which does not wait for it. */
function aroundIt(around, card) {
  drawn?.remove();
  drawn = null;
  const { spot, pins, trips, trips_source } = around;
  const frame = spot && h("div", { class: "atlas" });
  if (frame) drawMap(frame, spot, pins);
  return h("section", { class: "stack around" },
    h("h2", {}, "Autour de ce bien"),
    frame,
    h("p", { class: "small soft" },
      spot ? spot.says : "L'annonce ne dit pas sûrement où est ce bien : pas de carte.",
      trips_source && ` ${trips_source}`),
    trips.filter((one) => one.missing).map((one) =>
      h("p", { class: "small soft" }, `${one.name} : ${one.missing}`)),
    h("div", { class: "pair" }, market(around, card), risks(around)),
  );
}

async function drawMap(frame, spot, pins) {
  try {
    const { atlas, L, mark } = await import("/static/atlas.js");
    if (!frame.isConnected) return; // the page has been drawn again meanwhile
    const map = atlas(frame, "Carte autour de ce bien. Les flèches la déplacent, plus et moins la"
      + " rapprochent et l'éloignent.", { still: true });
    drawn = map;
    const at = [spot.latitude, spot.longitude];
    const here = h("span", { class: "hidden-text" }, "Ce bien");
    // A wide ring when the place is only known roughly, a point when the listing gives it.
    if (spot.around) {
      const look = { className: "near", weight: 1.5, interactive: false };
      L.circle(at, { ...look, radius: spot.around }).addTo(map);
      mark(spot, h("span", {}, here), 3000).addTo(map);
    } else mark(spot, h("span", { class: "at dot" }, here), 3000).addTo(map);
    for (const pin of pins) {
      mark(pin, h("span", { class: "at place" },
        h("span", {}, pin.name), pin.time && h("b", {}, pin.time))).addTo(map);
    }
    if (pins.length) {
      const points = [at, ...pins.map((pin) => [pin.latitude, pin.longitude])];
      map.fitBounds(L.latLngBounds(points).pad(0.2), { maxZoom: 14, animate: false });
    } else map.setView(at, spot.around > 1000 ? 12 : 14, { animate: false });
  } catch (error) {
    console.error(error);
    frame.replaceWith(h("p", { class: "small soft" },
      "La carte ne s'affiche pas. Rechargez la page."));
  }
}

/** What its price has been, and what else pleads for a better one. Clues, never advice. */
function toNegotiate({ says, steps, clues }) {
  return h("section", { class: "stack bargain" },
    h("h2", {}, "Pour négocier"),
    says && h("p", { class: "says" }, says),
    steps.length > 0 && h("ol", { class: "steps" }, steps.map((one) =>
      h("li", {}, h("b", {}, euros(one.price)), h("span", {}, one.words),
        h("span", { class: "small soft" }, dated(one.since))))),
    clues.length > 0 && h("ul", { class: "marks" },
      clues.map((one) => h("li", { class: "tag" }, one))),
    h("p", { class: "small soft" }, "Scout ne connaît que les prix qu'il a vus. Ce sont des"
      + " repères : ils ne disent pas ce que le vendeur acceptera."),
  );
}

function market({ market, no_market }) {
  return h("div", {},
    h("h3", {}, "Prix du marché"),
    !market ? h("p", { class: "soft" }, no_market) : [
      h("p", { class: "says" }, market.says),
      range(market),
      h("p", { class: "small soft" }, market.sales),
      h("p", { class: "small soft" }, market.source),
    ],
  );
}

/** The middle half of the sales, their middle, and this home: seen, then said. */
function range({ asked, low, usual, high }) {
  const [least, most] = [Math.min(low, asked), Math.max(high, asked)];
  const margin = (most - least) * 0.2 || 1;
  const at = (value) => `${((value - least + margin) / (most - least + 2 * margin)) * 100}%`;
  const point = (kind, value, words) =>
    h("span", { class: kind, style: { "--at": at(value) } }, words);
  const words = `Ce bien : ${euros(asked)}/m². La moitié des ventes est entre ${euros(low)} et`
    + ` ${euros(high)} le m², et ${euros(usual)} les partage en deux.`;
  return h("div", {},
    h("div", { class: "range", "aria-hidden": "true" },
      h("p", { class: "asked", style: { "--at": at(asked) } },
        h("span", {}, `Ce bien, ${euros(asked)}/m²`)),
      h("div", { class: "scale" },
        h("span", { class: "half", style: { "--at": at(low), "--to": at(high) } }),
        point("usual", usual),
        point("me", asked),
      ),
      h("p", { class: "marks" },
        point("low", low, number(low)), point("high", high, number(high))),
    ),
    h("p", { class: "hidden-text" }, words),
  );
}

const DANGERS = { met: "", not_met: "Attention : ", unknown: "À vérifier : " };

function risks({ dangers, no_dangers, dangers_source, dangers_page }) {
  return h("div", {},
    h("h3", {}, "Risques"),
    !dangers.length ? h("p", { class: "soft" }, no_dangers) : [
      h("ul", { class: "reasons" }, dangers.map((one) =>
        h("li", {}, sign(one.finding, DANGERS[one.finding]), h("span", {}, one.text)))),
      h("p", { class: "small soft" }, dangers_source),
      dangers_page && h("p", { class: "small" },
        h("a", outside(dangers_page), "Voir le rapport complet", icon("out"),
          h("span", { class: "hidden-text" }, " dans un nouvel onglet"))),
    ],
  );
}

// --- All that is known ---

/** `apart`: its sentence is not at the top of the page. */
function why(verdict, several, apart) {
  const group = (level, title) => {
    const reasons = verdict.reasons.filter((one) => one.level === level);
    return reasons.length > 0 && h("div", {}, h("h3", {}, title), reasonList(reasons));
  };
  return h("section", { class: "stack" },
    h("h2", {}, `Pourquoi ${VERDICTS[verdict.outcome][1]}`,
      several && ` pour « ${verdict.search} »`),
    apart && inWords(verdict),
    h("div", { class: "pair" },
      group("required", "Obligatoire"),
      group("wished", "Souhaité"),
    ),
    verdict.score !== null && h("p", { class: "small soft" },
      `${percent(verdict.score)} est la part de votre recherche que ce bien remplit, pas un avis` +
      " sur lui. Chaque critère et chaque souhait compte autant : entier s'il est rempli, à" +
      " moitié s'il reste à vérifier."),
  );
}

/** The home as each agency sells it. When Scout is wrong about it, the user takes one apart: that
 *  one is again a home to sort, and what was decided here stays here. */
function together(listings, apart) {
  const several = listings.length > 1;
  const name = ({ source, url }) =>
    !url ? h("b", {}, source) : h("a", outside(url), source, icon("out"),
      h("span", { class: "hidden-text" }, " dans un nouvel onglet"));
  const row = (one, rank) =>
    h("li", {},
      h("p", {},
        name(one),
        h("span", {}, one.prices.length ? euros(one.prices.at(-1).price) : "prix non précisé"),
        h("small", {}, troubles(one).join(" · ")),
        rank > 0 && one.joined && h("small", {}, one.joined),
      ),
      // Even of two: what was decided stays with the one that is left.
      button("small", "Séparer", ({ currentTarget }) => separate(currentTarget, one),
        { "aria-label": `Séparer ${seenOn([one.source])}` }),
    );
  return (several || apart.length > 0) && h("section", { class: "stack" },
    several && [
      h("h2", { id: "together", tabindex: -1 }, `${listings.length} annonces pour ce bien`),
      h("p", { class: "soft text" }, "Scout y a reconnu le même bien. S'il se trompe, séparez" +
        " l'annonce de trop : elle redevient un bien à trier."),
      h("ul", { class: "together" }, listings.map(row)),
    ],
    apart.length > 0 && h("ul", { class: "together" }, apart.map(takenApart)),
  );
}

const LIST = new Intl.ListFormat("fr");
const isPasted = (source) => source.startsWith("Texte collé"); // the API names it like a site

/** « l'annonce vue sur Safti », « les annonces vues sur Safti et Orpi », « le texte collé ». */
function seenOn(sources) {
  const sites = sources.filter((one) => !isPasted(one));
  const seen = `${sites.length > 1 ? "les annonces vues" : "l'annonce vue"} sur `;
  const texts = sources.filter(isPasted).map((one) => `le ${lowered(one)}`);
  const all = [sites.length > 0 && seen + LIST.format(new Set(sites)), ...texts];
  return LIST.format(new Set(all.filter(Boolean)));
}

/** Another home, that the user has separated from this one, just now or long ago. */
function takenApart({ id: home, listing_id, sources }) {
  const those = seenOn(sources);
  return h("li", { id: `apart-${home}`, class: "apart", tabindex: -1 },
    h("p", {},
      h("span", {}, `Vous avez séparé de ce bien ${those}.`),
      h("a", { href: estateAddress(home) }, "Voir l'autre bien"),
    ),
    button("small", "Réunir", ({ currentTarget }) => putBack(currentTarget, listing_id),
      { "aria-label": `Réunir avec ${those}` }),
  );
}

async function separate(button, { id: listing }) {
  let home;
  const done = await attempt(button, () => inTurn(async () => {
    ({ id: home } = await api(`/estates/${id}/listings/${listing}`, { method: "DELETE" }));
  }));
  if (done) await drawAgain(`apart-${home}`);
}

/** Then the page may lead to the other one: the home stays where the user has sorted it. */
async function putBack(button, listing) {
  const done = await attempt(button, () => inTurn(() =>
    api(`/estates/${id}/listings/${listing}`, { method: "PUT" })));
  if (done) await drawAgain("together");
}

/** All of the page changes with it. The keyboard goes on from what has just been done. */
async function drawAgain(place) {
  await reload(document.getElementById("main"), render);
  document.getElementById(place)?.focus();
}

/** What all of its listings say, once. Where one says something else, both are there. */
function allFacts(facts, listings) {
  const several = listings.length > 1;
  const one = ({ label, text, origin, quote, others }) =>
    h("div", {},
      h("dt", {}, label),
      h("dd", {}, text,
        origin !== USUAL && h("small", {}, ` ${origin}`),
        quote && h("q", {}, h("mark", {}, quote)),
        others.map((words) => h("small", {}, ` ${words}`)),
      ),
    );
  return h("section", { class: "stack" },
    h("h2", {}, several ? "Ce que disent les annonces" : "Ce que dit l'annonce"),
    !several && inTrouble(listings[0]),
    h("dl", {}, facts.map(one)),
  );
}

/** In whole sentences, what `troubles` says in a few words. */
function inTrouble({ channel, opened, unreadable, lost, last_seen_at, withdrawn_at }) {
  const gone = withdrawn_at && `Elle n'est plus en ligne depuis ${since(withdrawn_at)}.`;
  const why = channel === "site" ? "\u00a0: son site n'est plus lu" : "";
  return [
    gone && h("p", {}, !lost ? gone : `Scout ne l'a pas revue depuis ${since(last_seen_at)}${why}.` +
      " Ouvrez l'annonce pour savoir si elle est encore en ligne."),
    !opened && channel === "mail" && h("p", {}, "Scout ne la connaît que par une alerte : il" +
      " n'ouvre jamais les pages de ce site. Ouvrez l'annonce, puis envoyez-la-lui d'un clic pour" +
      " qu'il la lise en entier. ", h("a", { href: "/ajouter" }, "Comment faire")),
    !opened && channel !== "mail"
      && h("p", {}, "Scout n'a pas encore lu sa page. Il ne connaît que son adresse."),
    unreadable && h("p", {}, "Scout n'a pas pu lire sa page. Il ne connaît que son adresse :" +
      " ouvrez l'annonce pour en savoir plus."),
  ];
}

/** « hier », « le mardi 15 décembre »: today reads better as an hour. */
const since = (iso) => (dated(iso) === "aujourd'hui" ? clock(iso) : dated(iso));

/** What no field of the listing states. When its text speaks of it, the user reads the sentence:
 *  Scout does not conclude from a word. */
function toAsk(missing) {
  const isTold = (one) => one.quote || one.further;
  const silent = missing.filter((one) => !isTold(one)).map((one) => lowered(one.label));
  const told = missing.filter(isTold);
  const line = (title, ...words) =>
    h("li", {}, sign("unknown"), h("span", {}, h("b", {}, `${title} : `), words));
  return h("ul", { class: "reasons" },
    silent.length > 0 && line("Non précisé", `${silent.join(", ")}. À demander à l'agence.`),
    told.map(({ label, quote }) => quote
      ? line(label, "à vérifier, le texte dit : ", h("q", {}, h("mark", {}, quote)))
      : line(label, "à vérifier sur la page de l'annonce, la suite du texte en parle.")),
  );
}

/** The first one to read, the others folded: agencies often say the same in other words. */
function descriptions(listings) {
  const text = ({ description, reserve }) => [
    h("p", { class: "prose" }, description),
    reserve && h("p", { class: "small soft" }, reserve),
  ];
  const [first, ...others] = listings.filter((one) => one.description);
  return first && h("section", { class: "stack" },
    h("h2", {}, "Description", listings.length > 1 && ` (${first.source})`),
    text(first),
    others.map((one) =>
      h("details", {},
        h("summary", {}, `Description (${one.source})`),
        h("div", { class: "stack" }, text(one)),
      )),
  );
}

start(render);
