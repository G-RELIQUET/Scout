/** What the pages about properties share: how one looks, how the user sorts it, and the way from
 *  a list to one of them and back. */
import {
  area, button, count, dated, drawing, euros, fill, h, icon, once, path, percent, shape,
} from "/static/base.js";

// --- A property ---------------------------------------------------------------------------------

export const estateAddress = (id) => `/bien?id=${id}`;

/** « Maison de ville, Nantes, 289 000 € »: many have the same title. */
export const named = ({ title, city, price }) =>
  [title, city, price && euros(price)].filter(Boolean).join(", ");

/** Its photo, from its own site, which isn't told where the visit comes from. Else a drawing.
 *  `href` makes it a link, for the mouse only: the title beside it must lead there too. What it
 *  shows of the `score` and of the `total` is only seen: to be said elsewhere. */
export function photo(address, kind, { href, score = null, total = 0, eager = false } = {}) {
  const link = href && { href, tabindex: -1, "aria-hidden": "true" };
  return h(href ? "a" : "div", { class: "photo", ...link },
    drawing(kind),
    address && picture(address, eager),
    score !== null && h("span", { class: "score", "aria-hidden": "true" }, percent(score)),
    total > 1 && h("span", { class: "number", "aria-hidden": "true" }, icon("photo"), total),
  );
}

function picture(address, eager) {
  const image = h("img", {
    src: address,
    alt: "",
    referrerpolicy: "no-referrer",
    loading: eager ? "eager" : "lazy",
    decoding: "async",
    onerror: () => image.remove(),
  });
  return image;
}

/** Arrows over the `frame` of the first of several photos, to see the others without leaving the
 *  list. For the mouse and the finger only, like the link of the photo: the keyboard goes from one
 *  property to the next, and has the album of its page. No other photo is asked for before the
 *  first click. Then the next one always is, ahead. */
function turning(frame, addresses) {
  const total = addresses.length;
  const pictures = [frame.querySelector("img")];
  const at = (rank) => (pictures[rank] ??= picture(addresses[rank], true));
  let shown = 0;
  const show = () => fill(frame.querySelector(".number"), icon("photo"), `${shown + 1}/${total}`);
  const turn = (by) => {
    shown = (shown + by + total) % total;
    const image = at(shown);
    frame.querySelector(".drawing").after(image); // under the former one, until it has come
    const settle = () => {
      if (image !== at(shown)) return; // another click since
      for (const one of frame.querySelectorAll("img")) if (one !== image) one.remove();
    };
    image.decode().then(settle, () => {
      settle();
      if (image.complete && !image.naturalWidth) image.remove(); // it failed ahead of its turn
    });
    show();
    at((shown + by + total) % total);
  };
  const arrow = (side, by) =>
    button(side, icon(side), ({ currentTarget }) => {
      turn(by);
      // In « Nouveautés », the keys act on the property that has the focus: on this one.
      currentTarget.closest("article").focus({ preventScroll: true });
    }, { tabindex: -1, "aria-hidden": "true", onmousedown: (event) => event.preventDefault() });
  show();
  return h("div", { class: "photos" }, frame, arrow("left", -1), arrow("right", 1));
}

/** What the score of a verdict means. Never called « note »: the user writes one too. */
export const meets = (score) => ["Répond à ", h("b", {}, percent(score)), " de votre recherche."];

/** « 289 000 € », what it lost or gained, and the price of a m². */
export function price(card) {
  const known = card.price && card.previous_price;
  return h("p", { class: "price" },
    card.price ? euros(card.price) : h("span", { class: "soft" }, "Prix non précisé"),
    known && change(card.price - card.previous_price, card.price_changed_at),
    card.price_per_m2 && h("small", {}, `${euros(card.price_per_m2)}/m²`),
  );
}

/** « ↓ 11 000 € ». */
function change(difference, since = null) {
  if (!difference) return null;
  const drop = difference < 0;
  const title = since && `Depuis ${dated(since)}`;
  return h("span", { class: drop ? "drop" : "rise", title },
    icon(drop ? "down" : "up"),
    h("span", { class: "hidden-text" }, drop ? "Baisse de " : "Hausse de "),
    euros(Math.abs(difference)),
  );
}

/** The town and the energy label, then areas and rooms in one line. What the listing doesn't say
 *  is left out. */
export function figures(card) {
  const town = card.postcode ? `${card.city} (${card.postcode})` : card.city;
  const lines = [
    card.living_area && area(card.living_area),
    card.rooms && count(card.rooms, "pièce"),
    card.bedrooms !== null && count(card.bedrooms, "chambre"),
    card.land_area && `terrain de ${area(card.land_area)}`,
  ].filter(Boolean);
  const list = h("ul", { class: "figures" },
    card.city && h("li", { class: "town" }, town),
    card.energy_class && h("li", { class: "energy" }, "DPE ", dpe(card.energy_class)),
    lines.map((one) => h("li", {}, one)),
  );
  return [list, trips(card.trips)];
}

const BY = { car: "en voiture", walk: "à pied" };

/** « Travail 20 min · Famille 35 min »: how long to the places that count. One sign for all when
 *  they are reached the same way. A time that lacks says why to who asks. */
function trips(all) {
  if (!all.length) return null;
  const same = all.every((one) => one.by === all[0].by);
  return h("ul", { class: "figures trips small" }, all.map((one, rank) =>
    h("li", { title: one.missing },
      (!same || rank === 0) && icon(one.by),
      h("span", { "aria-hidden": "true" }, one.name, " ", h("b", {}, one.time ?? "?")),
      h("span", { class: "hidden-text" }, heard(one)),
    )));
}

const heard = ({ name, by, time, missing }) => {
  if (!time) return `${name}, temps inconnu ${BY[by]}. ${missing}`;
  return `${name}, ${time.startsWith("plus") ? "" : "environ "}${time} ${BY[by]}`;
};

/** The letter of the energy label, in its official colour. */
const dpe = (letter) => h("span", { class: "dpe", data: { class: letter } }, letter);

const FINDINGS = { met: "Oui : ", not_met: "Non : ", unknown: "À vérifier : " };

/** The sign of a finding: a check, a cross or a question. */
export function sign(finding, words = FINDINGS[finding]) {
  return h("span", { class: "sign", data: { finding } },
    icon(finding),
    h("span", { class: "hidden-text" }, words),
  );
}

/** The reasons that count the most: what discards, what is missing, else what pleases. */
export function mainReasons({ outcome, reasons }, most = 3) {
  const required = reasons.filter((one) => one.level === "required");
  const missing = required.filter((one) => one.finding === "unknown");
  if (outcome === "discarded") {
    const failed = required.filter((one) => one.finding === "not_met");
    return [...failed, ...missing.filter((one) => one.strict)].slice(0, most);
  }
  const pleasing = reasons.filter((one) => one.level === "wished" && one.finding === "met");
  return [...missing, ...pleasing].slice(0, most);
}

/** Each reason with its sign, and the words of the listing that prove it. */
export function reasonList(reasons) {
  const quote = (one) => one.quote && [" ", h("q", {}, h("mark", {}, one.quote))];
  return reasons.length > 0 && h("ul", { class: "reasons" },
    reasons.map((one) => h("li", {}, sign(one.finding), h("span", {}, one.text, quote(one)))),
  );
}

/** « Étage » becomes « étage », and « DPE » stays as it is. */
export const lowered = (label) =>
  label.replace(/^\p{Lu}(?!\p{Lu})/u, (letter) => letter.toLowerCase());

/** What Claude thinks of it in one sentence, then what is still to check. As long as it has not
 *  read the listing, the reasons that count the most: and always when Scout discards it, for they
 *  say why. */
function opinion(verdict) {
  if (!verdict.summary || verdict.outcome === "discarded") return reasonList(mainReasons(verdict));
  const missing = verdict.reasons
    .filter((one) => one.level === "required" && one.finding === "unknown")
    .map((one) => lowered(one.label));
  return [
    h("p", { class: "summary" }, verdict.summary),
    missing.length > 0 && h("ul", { class: "reasons" },
      h("li", {},
        h("span", { class: "sign", data: { finding: "unknown" }, "aria-hidden": "true" },
          icon("unknown")),
        h("span", {}, `À vérifier : ${missing.join(", ")}`),
      )),
  ];
}

/** The way to its page. The town is for those who only hear the links. */
export const titleLink = (card) =>
  h("a", { href: estateAddress(card.id) },
    card.title,
    card.city && h("span", { class: "hidden-text" }, `, ${card.city}`),
  );

/** One property in a list: its photo, what is known of it, and the `actions` at the bottom. */
export function estateRow(card, ...actions) {
  const href = estateAddress(card.id);
  const data = { id: card.id, gone: !card.online };
  const many = card.photo_count > 1 && ` · ${count(card.photo_count, "photo")}`;
  const photos = many && h("span", { class: "hidden-text" }, many); // those who see have a badge
  const score = card.verdict?.score ?? null;
  const several = card.photos.length > 1;
  const total = several ? card.photos.length : card.photo_count;
  const cover = photo(card.photos[0], card.kind, { href, score, total });
  return h("article", { class: "estate", data, "aria-label": named(card) },
    several ? turning(cover, card.photos) : cover,
    h("div", { class: "facts" },
      h("h2", {}, titleLink(card)),
      price(card), // shown first, see base.css: from title to title, it would go with the next one
      figures(card),
      score !== null && h("p", { class: "hidden-text" }, meets(score)),
      card.verdict && opinion(card.verdict),
      h("p", { class: "small soft" }, origin(card), photos),
    ),
    actions.some(Boolean) && h("div", { class: "actions" }, actions),
  );
}

/** « Safti, Orpi · publiée hier · plus disponible ». Several of one site are counted. */
export function origin(card) {
  const sites = [...new Set(card.links.map((link) => link.source))];
  return [
    sites.join(", "),
    card.links.length > sites.length && `${card.links.length} annonces`,
    card.published_at ? `publiée ${dated(card.published_at)}` : `vue ${dated(card.first_seen_at)}`,
    ...troubles(card),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Of a property, or of one of its listings: why Scout knows little of it, or no longer. */
export const troubles = (one) =>
  [
    !one.opened && (one.channel === "mail" ? "vue dans une alerte" : "page pas encore lue"),
    one.unreadable && "page que Scout n'a pas pu lire",
    !one.online && (one.lost ? "pas revue depuis un mois" : "plus disponible"),
  ].filter(Boolean);

/** Grey shapes of the rows to come, for a page that waits for them. */
export const skeletonRows = () =>
  h("div", { class: "rows" },
    Array.from({ length: 6 }, () =>
      h("div", { class: "estate" },
        h("div", { class: "photo skeleton" }),
        h("div", { class: "facts" }, ["9rem", "60%", "80%"].map(shape)),
      )),
  );

// --- What the user decides of it ---------------------------------------------------------------

/** The drawers of « Nouveautés », where properties wait to be sorted. */
export const DRAWERS = {
  new: "Nouvelles",
  stock: "Déjà en ligne",
  discarded: "Écartées par Scout",
};

/** The way to one of them, for a search. The first drawer is the page itself. */
export const drawerAddress = ({ tab, ...others }) =>
  path("/", { ...others, tab: tab === "new" ? null : tab });

/** Said of a property put back among those to sort. In no drawer: it is no longer online, or no
 *  search wants it. */
export const whereItIs = (drawer) =>
  drawer
    ? [
        "De retour dans ",
        h("a", { href: drawerAddress({ search: drawer.search_id, tab: drawer.tab }) },
          DRAWERS[drawer.tab]),
      ]
    : "Ce bien n'est dans aucune liste à trier. Pour le retrouver, gardez-le.";

/** How far the user is with a property that was kept. In the words of scout/core/decision.py. */
export const STEPS = {
  to_contact: "À contacter",
  to_visit: "À visiter",
  visit_planned: "Visite prévue",
  visited: "Visité",
  offer_made: "Offre faite",
  given_up: "Sans suite",
};

/** A heart for the photo of a property, to press and to press again: it goes with any step. On a
 *  property still to sort, it keeps it too. One that was discarded has none. `heart.beat(loved)`
 *  shows whether it is on. */
export function heartOf(card, press) {
  const name = `Coup de cœur : ${named(card)}`;
  const heart = button("heart", icon("heart"), once(press), { "aria-label": name });
  heart.beat = (loved) => heart.setAttribute("aria-pressed", Boolean(loved));
  heart.beat(card.decision?.loved);
  return heart;
}

/** Said once the server knows it. */
export const beats = (loved) =>
  loved ? "Dans vos coups de cœur" : "Retiré de vos coups de cœur";

/** The list to choose it from, once a property is kept. `name` is for who only hears it. */
export function stepField(name, value, onchange) {
  const select = h("select", { onchange, "aria-label": name },
    Object.entries(STEPS).map(([step, words]) => h("option", { value: step }, words)),
  );
  select.value = value;
  return h("div", { class: "step" }, h("span", { "aria-hidden": "true" }, "Étape"), select);
}

/** Why a property was discarded. In the inbox, the keys 1 to 7 follow this order. */
export const REFUSALS = {
  price: "trop cher",
  place: "mal situé",
  size: "surface ou pièces",
  condition: "trop de travaux",
  looks: "ne me plaît pas",
  known: "déjà vu",
  other: "autre raison",
};

/** The note of a property as long as the server does not have it, kept by this browser: typed a
 *  moment ago, or before the property was sorted, for the server only keeps it with a choice.
 *  `watch(hear)`: `hear(text)` when it is typed in another tab. */
export function draft(id) {
  const key = `scout-note-${id}`;
  return {
    get: () => localStorage.getItem(key),
    set: (text) => localStorage.setItem(key, text),
    clear: () => localStorage.removeItem(key),
    watch: (hear) =>
      addEventListener("storage", ({ key: changed, newValue }) =>
        changed === key && newValue !== null && hear(newValue)),
  };
}

/** Requests that the server must hear in the order of the clicks: `const inTurn = queue()`, then
 *  `await inTurn(() => api(…))`. One that fails does not hold the next ones.
 *
 *  Who decides and leaves at once is ahead of the queue. If the page closes before the answer,
 *  `leave` sends the wish by itself: only the last one for each property, its `id`. */
export function queue() {
  let last = Promise.resolve();
  const late = new Map();
  addEventListener("pagehide", () => late.forEach((leave) => leave()));
  return (action, id, leave) => {
    const mine = last.then(action);
    last = mine.catch(() => {});
    if (leave) {
      late.set(id, leave);
      last.then(() => late.get(id) === leave && late.delete(id));
    }
    return mine;
  };
}

/** The next rows of a list, `least` of them when there are as many. `read(offset)` gives a page of
 *  it: `{ estates, total }`, and more. The answer is the last page, with the `fresh` ones, which
 *  are not in `known`, and how many are left after them: `rest`.
 *
 *  From the first row each time: what was sorted or withdrawn since moves all those that follow,
 *  and some would be skipped. */
export async function readOn(read, known, least = 20) {
  const fresh = new Map();
  let offset = 0;
  let page;
  do {
    page = await read(offset);
    for (const card of page.estates) if (!known.has(card.id)) fresh.set(card.id, card);
    offset += page.estates.length;
  } while (page.estates.length && offset < page.total && fresh.size < least);
  return { ...page, fresh: [...fresh.values()], rest: page.total - offset };
}

// --- There and back ----------------------------------------------------------------------------

const PLACE = "scout-place"; // in this tab of the browser only

/** The address of the page that the user comes from. Null when nothing was noted there. */
export const cameFrom = () => JSON.parse(sessionStorage.getItem(PLACE))?.address ?? null;

/** Notes this address before leaving it for a property. A list has more to note: `wayBack`. */
export const comesFrom = (address) => sessionStorage.setItem(PLACE, JSON.stringify({ address }));

/** Shows a row, and gives it the keyboard. */
export function reach(line) {
  line?.firstElementChild.focus({ preventScroll: true });
  line?.scrollIntoView({ block: "nearest" });
}

/** From a list to one of its properties, then back to the same row at the same height.
 *  `list` holds one `<li data-id>` for each property, with its `estateRow`.
 *
 *  - `leaving(event)`: for every click in the list.
 *  - `recall()`: where the user was, told once, or null. As many `rows` have to be there again.
 *  - `comeBack(place)`: once they are. If the property was sorted meanwhile, to its neighbour.
 *    From elsewhere than a row (the map, see `comesFrom`), there is none to go back to.
 *  - `again()`: loads the page again, at the same place, for it is no longer true. */
export function wayBack(list) {
  history.scrollRestoration = "manual"; // the list is not there yet when a browser scrolls
  // A browser may also bring the page back as it was: too old.
  addEventListener("pageshow", (event) => event.persisted && location.reload());

  const here = location.pathname + location.search;
  const leaving = (event) => {
    const line = event.target.closest(".rows > li");
    const elsewhere = event.ctrlKey || event.metaKey || event.shiftKey; // another tab or window
    if (line && !elsewhere && event.target.closest("a")?.pathname === "/bien") keep(line);
  };
  const keep = (line) => {
    const lines = [line, line.nextElementSibling, line.previousElementSibling].filter(Boolean);
    const place = {
      address: here,
      rows: list.children.length,
      ids: lines.map((one) => one.dataset.id),
      top: line.getBoundingClientRect().top,
    };
    sessionStorage.setItem(PLACE, JSON.stringify(place));
  };
  const recall = () => {
    const place = JSON.parse(sessionStorage.getItem(PLACE));
    if (place?.address !== here) return null;
    sessionStorage.removeItem(PLACE);
    return place;
  };
  const comeBack = ({ ids = [], top }) => {
    const line = ids.map((id) => list.querySelector(`:scope > [data-id="${id}"]`)).find(Boolean);
    if (!line) return;
    const row = line.firstElementChild;
    row.focus({ preventScroll: true });
    row.dataset.back = ""; // a ring, even for the mouse: here is where you were
    row.addEventListener("blur", () => delete row.dataset.back, { once: true });
    scrollBy(0, line.getBoundingClientRect().top - top);
  };
  const again = () => {
    const line = [...list.children].find((one) => one.getBoundingClientRect().bottom > 0);
    if (line) keep(line);
    location.reload();
  };
  return { leaving, recall, comeBack, again };
}
