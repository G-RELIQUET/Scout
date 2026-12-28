/** « Nouveautés »: the properties to sort, one drawer at a time.
 *
 * One click sorts. The card gives way to another of the same height, so that nothing moves under
 * the pointer, and the request follows: if it fails, the first one comes back. On the server, what
 * is sorted leaves its drawer. On the screen it stays, hence two states for each property:
 * `wanted`, what the user sees, and `saved`, what the server knows. */

import {
  api, asked, attempt, button, count, empty, euros, fill, h, icon, link, number, once, onOthers,
  onStatus, path, refill, start, tellOthers, write,
} from "/static/base.js";
import {
  comesFrom, draft, drawerAddress, DRAWERS, estateAddress, estateRow, figures, heartOf, named,
  price, queue, reach, readOn, REFUSALS, skeletonRows, titleLink, wayBack,
} from "/static/estate.js";

/** What each drawer holds, and what to say when it is empty. */
const TABS = {
  new: ["Arrivées depuis le début de votre recherche.", "Rien de nouveau"],
  stock: ["Elles étaient en ligne avant votre recherche.", "Rien à trier ici"],
  discarded: ["Il leur manque un de vos critères obligatoires.", "Rien d'écarté ici"],
};
const REASONS = Object.entries(REFUSALS);

const tab = Object.hasOwn(TABS, asked("tab")) ? asked("tab") : "new";
const because = tab === "discarded" ? asked("because") : null;
const since = Date.parse(asked("since")); // when the user last saw this drawer, else NaN
if (tab !== "new") document.title = `Nouveautés · ${DRAWERS[tab]} · Scout`;

/** The address of this page, with something else chosen. */
const here = (changes) =>
  drawerAddress({ search: asked("search"), tab, because: null, ...changes });

let search = null; // the one on the screen
let counts = null; // how many each drawer holds on the server
let total = 0; // how many this list has there, those that are not on the screen included
let rest = 0; // how many followed the last row when it was read. Beyond, they have arrived since
let before = 0; // how many « Nouvelles » there were then
let drawnAt = null;
let status = null;
let lastEnd = null; // of a pass, as far as this list knows
let judgedAt = null; // when the criteria last changed, as far as it knows
let stale = false; // they have changed since: any row may be wrong
let sorted = []; // those that the user has just sorted, the last one at the end
// By id, in the order of the list: { card, line, row, frame, saved, wanted }. `frame` is its photo.
const items = new Map();
const list = h("ol", { class: "rows", data: { tab } });
const foot = h("div", { class: "foot" });
const { leaving, recall, comeBack } = wayBack(list);
const inTurn = queue();

async function render(main) {
  const title = h("h1", {}, "Nouveautés");
  const searches = await api("/searches");
  const active = searches.filter((one) => one.active);
  if (!active.length) return fill(main, title, nothingAsked(searches.length));
  search = active.find((one) => String(one.id) === asked("search")) ?? active[0];
  map.href = path("/carte", { search: search.id });

  const place = recall();
  const { refusals } = await extend(place?.rows);
  const heard = { onkeydown: pressed, onkeyup: showWhole, onclick: leaving };
  const rows = h("div", heard, list, foot, late);
  const ways = h("div", { class: "ways" }, tabs, notices);
  fill(main, head(title, active), ways, keys, tooStrict(refusals), rows, told);
  redraw();
  if (place) comeBack(place);
  onStatus(follow);
}

// --- Above the list ---

const head = (title, active) =>
  h("div", { class: "head" },
    h("div", { class: "title" },
      title,
      link("/ajouter", [icon("add"), h("span", {}, "Ajouter une annonce")]),
    ),
    active.length > 1 && h("nav", { class: "row", "aria-label": "Vos recherches" },
      active.map((one) => link(here({ search: one.id }), one.name, "small", one === search))),
    wanted(),
  );

/** What the user looks for: the kind, the place and the price in large, the rest below. */
function wanted() {
  const [first, ...others] = search.summary.split(" · ");
  const change = { href: searchPage(), "aria-label": "Modifier cette recherche" };
  return h("div", { class: "wanted" },
    h("p", { class: "lead" }, first),
    h("p", { class: "soft" }, others.map((one) => `${one}\u00a0· `), h("a", change, "Modifier")),
  );
}

const searchPage = (key) => path("/recherche", { id: search.id }) + (key ? `#${key}` : "");

const badges = {};
const tabs = h("nav", { class: "tabs", "aria-label": "Annonces à trier" },
  Object.entries(DRAWERS).map(([name, label]) =>
    h("a", { href: here({ tab: name }), "aria-current": name === tab ? "page" : null },
      label, " ", (badges[name] = h("span", { class: "count" })))),
);

const SHORTCUTS = [
  [["J", "→"], "bien suivant"], [["K", "←"], "bien précédent"], [["↑", "↓"], "autre rangée"],
  [["G"], "garder"], [["C"], "coup de cœur"],
  ...(tab === "discarded" ? [] : [[["E"], "écarter"], [["1 à 7"], "dire pourquoi"]]),
  [["Z"], "annuler le dernier choix"], [["O", "Entrée"], "ouvrir la fiche"],
];
const keys = h("div", { class: "keys", id: "keys", hidden: true },
  h("p", {}, "Cliquez sur un bien, ou allez-y avec la touche Tab. Ensuite :"),
  h("ul", {}, SHORTCUTS.map(([names, words]) =>
    h("li", {}, names.map((name) => [h("kbd", {}, name), " "]), words))),
);
function toggleKeys(event) {
  keys.hidden = !keys.hidden;
  event.currentTarget.setAttribute("aria-expanded", !keys.hidden);
}

const told = h("p", { class: "hidden-text", role: "status" });
const news = h("div", { class: "news", role: "status" });
const map = link("/carte", [icon("map"), h("span", {}, "Carte")], "small");
map.addEventListener("click", () => comesFrom(location.pathname + location.search));
const notices = h("div", { class: "told" },
  h("div", { class: "slot" }, h("p", { class: "soft" }, TABS[tab][0]), news),
  map,
  button("small", [icon("keyboard"), h("span", {}, "Raccourcis clavier")], toggleKeys,
    { "aria-expanded": false, "aria-controls": "keys" }),
);

const strict = new Map(); // by criterion, how to write again how many it discards

/** The criteria that discard a property all by themselves, and the way to set them. */
function tooStrict(refusals) {
  const one = ({ key, label, estates }) => {
    const words = (many) => `${label} : ${count(many, "bien")}`;
    const way = link(here({ because: key }), words(estates), "small", key === because);
    strict.set(key, (many) => write(way, words(many)));
    return h("li", {},
      way,
      key !== "transaction" && // the form does not ask for that one
        h("a", { href: searchPage(key), "aria-label": `Régler le critère ${label}` }, "Régler"),
    );
  };
  return refusals.length > 0 && h("section", { class: "strict", "aria-labelledby": "strict" },
    h("h2", { id: "strict" }, "Écartées à cause d'un seul critère"),
    h("p", { class: "soft" },
      "Sans lui, Scout vous les aurait montrées. S'il est trop strict, réglez-le."),
    h("ul", {}, refusals.map(one)),
    because && h("p", {}, h("a", { href: here() }, "Voir toutes les annonces écartées")),
  );
}

// --- The list ---

const drawer = (offset) => api(path(`/searches/${search.id}/inbox`, { tab, because, offset }));

/** How many are in the drawer, and not on the screen. What was sorted here has left it. */
const beyond = () =>
  Math.max(0, total - [...items.values()].filter((item) => !item.saved).length);

/** Adds the rows that follow: those that have arrived since are among them. */
const extend = (least) =>
  inTurn(async () => {
    const page = await readOn(drawer, items, least);
    page.fresh.forEach(add);
    ({ counts, total, rest } = page);
    if (!drawnAt) remember();
    if (notices.dataset.news === tab && !stale) untell();
    return page;
  });

function remember() {
  before = counts.new;
  drawnAt = new Date().toISOString();
}

async function more(event) {
  const end = list.lastElementChild;
  if (!(await attempt(event.currentTarget, () => extend()))) return;
  redraw();
  reach(end.nextElementSibling);
}

function add(card) {
  const item = { card, saved: null, wanted: null };
  const action = (kind, choice, sign, words) =>
    button(kind, [icon(sign), words], () => sort(item, choice),
      { "aria-label": `${words} : ${named(card)}` });
  item.row = estateRow(card,
    action("keep", "to_contact", "met", tab === "discarded" ? "Garder quand même" : "Garder"),
    tab !== "discarded" && action(null, "discarded", "not_met", "Écarter"),
  );
  item.row.querySelector(".facts").after(heartOf(card, () => love(item)));
  item.row.tabIndex = -1; // for the keys, see `pressed`
  item.frame = item.row.firstElementChild;
  if (Date.parse(card.first_seen_at) > since) {
    item.row.querySelector(".facts").prepend(h("p", { class: "tag stamp" }, "Vient d'arriver"));
  }
  item.line = h("li", { data: { id: card.id } }, item.row);
  list.append(item.line);
  items.set(card.id, item);
}

/** Why it was discarded: to click, or by the digits of the keyboard. */
const reasonsOf = (item, label) =>
  h("div", { class: "why", role: "group", "aria-label": label },
    REASONS.map(([reason, words], index) =>
      button("small", [h("kbd", { "aria-hidden": "true" }, index + 1), words],
        once(() => sort(item, "discarded", item.wanted.reason === reason ? null : reason)),
        { data: { reason } })),
  );

/** What takes the place of a card once it is sorted: its photo stays, for the page to be still
 *  one of photos, and what may come next takes the place of what helped to decide. */
function sortedCard(item, height) {
  const { card, frame, wanted } = item;
  const kept = wanted.choice !== "discarded";
  const [done, picture] = kept ? ["Gardé", "met"] : ["Écarté", "not_met"];
  const about = {
    class: "estate sorted", data: { gone: !kept }, tabindex: -1,
    style: { height: `${height}px` },
    "aria-label": `${done} : ${named(card)}`,
  };
  const where = [card.city, card.price && euros(card.price)].filter(Boolean).join(", ");
  return h("article", about,
    frame,
    h("div", { class: "facts" },
      h("p", { class: "tag stamp" }, icon(picture), done),
      h("h2", {}, titleLink(card)),
      kept ? [price(card), figures(card)] : h("p", { class: "soft" }, where),
      wanted.choice === "to_contact" && h("p", { class: "next" }, "À vous de contacter l'agence."),
      !kept && [
        h("p", { class: "next" }, "Pourquoi ?"),
        reasonsOf(item, "Raison, si vous voulez"),
        h("p", { class: "small", data: { other: true } },
          h("a", { href: `${estateAddress(card.id)}#note` }, "L'écrire dans une note")),
      ],
    ),
    kept && heartOf(card, () => love(item)),
    h("div", { class: "actions" },
      button(null, [icon("undo"), "Annuler"], () => sort(item),
        { "aria-label": `Annuler : ${named(card)}` }),
      link(kept ? "/suivi" : "/suivi?choice=discarded", kept ? "Voir le suivi" : "Biens écartés"),
    ),
  );
}

// --- Sorting ---

/** Sorts a property, or puts it back when there is no `choice`: shown now, saved next. */
async function sort(item, choice = null, reason = null, loved = false) {
  const wanted = choice && { choice, reason, loved };
  show(item, wanted);
  const action = () => save(item, wanted);
  const last = () => leave(item, wanted);
  const done = await attempt(null, () => inTurn(action, item.card.id, last));
  if (!done && item.wanted === wanted) show(item, item.saved);
}

/** The heart keeps a property, then comes and goes without changing its step. */
function love(item) {
  const { choice, loved } = item.wanted ?? {};
  const isKept = choice && choice !== "discarded";
  return sort(item, isKept ? choice : "to_contact", null, !(isKept && loved));
}

/** A note written before its property was sorted goes with the choice. It comes back with an
 *  undo, for the server then forgets it. The property may have been put with another one since
 *  the list was drawn: the server says which one holds the choice, for the next click. */
async function save(item, wanted) {
  const address = `/estates/${item.home ?? item.card.id}/decision`;
  const typed = draft(item.card.id);
  if (wanted) {
    item.note = typed.get() ?? item.note;
    const body = { ...wanted, note: item.note };
    ({ id: item.home } = await api(address, { method: "PUT", body, keepalive: true }));
    typed.clear();
  } else {
    if (item.note) typed.set(item.note);
    await api(address, { method: "DELETE", keepalive: true });
  }
  learn(item, wanted);
  tellOthers({ id: item.card.id, wanted, note: item.note });
}

/** This page won't be there for the answer: the other tabs hear of it at once. */
function leave(item, wanted) {
  save(item, wanted).catch(() => {});
  tellOthers({ id: item.card.id, wanted, note: item.note });
}

/** This is now what the server knows of a property. The counts follow at once, then for good. */
function learn(item, saved) {
  const back = Boolean(item.saved) - Boolean(saved);
  counts[tab] = Math.max(0, counts[tab] + back);
  total = Math.max(0, total + back);
  item.saved = saved;
  redraw();
  recount();
}

let later = null;

/** Asks the server where it is, once the user stops for a moment. */
function recount() {
  clearTimeout(later);
  later = setTimeout(() => inTurn(look).then(redraw).catch(() => {}), 500);
}

// Sorted in another tab of the browser.
onOthers(({ id, wanted, note }) => {
  const item = items.get(id);
  if (!item) return counts && recount();
  item.note = note;
  learn(item, wanted);
  show(item, wanted);
});

function show(item, wanted) {
  const { line, row } = item;
  const changed = item.wanted?.choice !== wanted?.choice;
  item.wanted = wanted;
  sorted = sorted.filter((one) => one !== item);
  if (wanted) sorted.push(item);
  const asked = late.contains(document.activeElement);
  late.hidden = true;
  if (changed) {
    const inside = line.contains(document.activeElement);
    const { height } = line.firstElementChild.getBoundingClientRect();
    if (!wanted) row.prepend(item.frame);
    fill(line, wanted ? sortedCard(item, height) : row);
    if (inside) line.firstElementChild.focus({ preventScroll: true });
  }
  line.querySelector(".heart")?.beat(wanted?.loved);
  for (const one of line.querySelectorAll("[data-reason]")) {
    one.setAttribute("aria-pressed", one.dataset.reason === wanted.reason);
  }
  // Its place is kept, or the reasons would move under the pointer.
  const other = line.querySelector("[data-other]");
  if (other) other.style.visibility = wanted.reason === "other" ? null : "hidden";
  if (asked) (back.isConnected ? back : line.firstElementChild).focus({ preventScroll: true });
  redraw();
}

// Sorted by a key, the property is behind the keyboard, which is on the next one. When it is out
// of sight, its reasons are asked for at the bottom of the window.
const late = h("div", { class: "late pill", hidden: true });
let back = null; // where the keyboard was then

function remind(item) {
  const { top, bottom } = item.line.querySelector(".why").getBoundingClientRect();
  const { scrollPaddingTop, scrollPaddingBottom } = getComputedStyle(document.documentElement);
  const last = innerHeight - parseFloat(scrollPaddingBottom);
  if (top >= parseFloat(scrollPaddingTop) && bottom <= last) return;
  const title = `Pourquoi avoir écarté ce bien : ${named(item.card)}`;
  fill(late, h("p", {}, "Écarté. Pourquoi ?"), reasonsOf(item, title));
  late.hidden = false;
  // They must not hide what the keyboard has just reached.
  document.documentElement.style.setProperty("--late", `${late.offsetHeight}px`);
  back = document.activeElement;
  back.scrollIntoView({ block: "nearest" });
}

// --- The keyboard ---

/** One key is enough, once the focus is in the list. */
function pressed(event) {
  if (event.ctrlKey || event.altKey || event.metaKey) return;
  event.currentTarget.dataset.keys = ""; // the numbers of the reasons are of use from now on
  const lines = [...list.children];
  const at = lines.indexOf(event.target.closest(".rows > li"));
  const item = items.get(Number(lines[at]?.dataset.id));
  const target = item?.wanted ? item : sorted.at(-1); // of an undo, or of a reason
  const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
  const line = late.contains(event.target) ? null : aimedAt(key, lines, at);
  // On a French keyboard, the digits above the letters need Shift: read the place of the key.
  const digit = /^[1-7]$/.test(key) ? key : /^Digit([1-7])$/.exec(event.code)?.[1];
  const [reason, words] = REASONS[digit - 1] ?? [];
  const opens = key === "o" || (key === "Enter" && event.target.matches("article"));

  if (line) reach(line);
  else if (event.repeat) return;
  else if (key === "g" && item) sortAndGoOn(item, "to_contact", "Gardé");
  else if (key === "c" && item) {
    love(item);
    goOn(item, item.wanted.loved ? "Coup de cœur, gardé" : "Gardé, sans coup de cœur");
  }
  else if (key === "e" && item && tab !== "discarded") sortAndGoOn(item, "discarded", "Écarté");
  else if (key === "z" && target) {
    sort(target);
    reach(target.line);
    fill(told, `Annulé : ${named(target.card)}.`);
  }
  else if (opens && item) item.line.querySelector("h2 a").click();
  else if (reason && target?.wanted.choice === "discarded") {
    sort(target, "discarded", reason);
    fill(told, `Raison : ${words}`);
  } else return;
  event.preventDefault();
}

/** The property that a key leads to, from the one at this place, or from below the list. The
 *  arrows go where they point: how many stand side by side depends on the window. */
function aimedAt(key, lines, at) {
  const last = lines.at(-1);
  const abreast = lines.filter((one) => one.offsetTop === lines[0].offsetTop).length;
  const rows = { ArrowDown: abreast, ArrowUp: -abreast };
  const steps = { j: 1, ArrowRight: 1, k: -1, ArrowLeft: -1, ...rows };
  const step = steps[key];
  if (!step) return null;
  if (at < 0) return key === "ArrowUp" || key === "k" ? last : null;
  // The last row may be too short to have one just below.
  const below = key === "ArrowDown" && last.offsetTop > lines[at].offsetTop && last;
  return lines[at + step] ?? (below || null);
}

let hinted = false; // that the digits give a reason: a screen reader says it once

function sortAndGoOn(item, choice, words) {
  const isKept = item.wanted && item.wanted.choice !== "discarded";
  const isDone = choice === "to_contact" ? isKept : item.wanted?.choice === choice;
  if (!isDone) sort(item, choice); // one that is kept already keeps its step and its heart
  goOn(item, words);
  if (choice === "discarded") remind(item);
}

/** Says what was done of a property, and gives the keyboard to the next one. */
function goOn(item, words) {
  const { choice } = item.wanted;
  const hint = choice === "discarded" && !hinted;
  fill(told, `${words} : ${named(item.card)}.`, hint && " Pour dire pourquoi : touches 1 à 7.");
  hinted ||= hint;
  const all = [...items.values()];
  const following = all.slice(all.indexOf(item)).find((one) => !one.wanted);
  const next = following ?? (beyond() > 0 ? null : all.find((one) => !one.wanted));
  if (next) reach(next.line);
  else foot.querySelector("a, button")?.focus();
}

/** With the Tab key, a browser only shows the button that it reaches: show its property too. Not
 *  whenever the focus comes in: it also does when the user clicks to come back to the window, and
 *  the list would move under the pointer. */
function showWhole({ key, target }) {
  const line = target.closest(".rows > li");
  if (!line || key !== "Tab") return;
  line.scrollIntoView({ block: "nearest" });
  target.scrollIntoView({ block: "nearest" }); // when the row is taller than the window
}

// --- While the page stays open ---

const AGAIN = "Actualiser la liste";
let wasReading = false;

/** Every ten seconds. What a pass found, be it over the sites or the alerts, is told once it ends,
 *  or at once to who waits for it. So are other criteria, once Scout has judged with them, what
 *  Claude thinks of a property on the screen, and those that have left the drawer. The list does
 *  not move. */
async function follow(latest) {
  status = latest;
  const ended = status.last_pass_at ?? "never";
  const judged = Date.parse(status.judged_at) || 0;
  lastEnd ??= ended;
  judgedAt ??= judged;
  stale ||= judged > judgedAt && items.size > 0;
  const waiting = status.searching && !news.hasChildNodes() && done();
  const read = status.reading || wasReading;
  wasReading = status.reading;
  if (ended !== lastEnd || judged > judgedAt || waiting || read) {
    // When it fails, the top bar says that the dashboard is silent: asked again later.
    await inTurn(look)
      .then(() => ([lastEnd, judgedAt] = [ended, judged]))
      .catch(() => {});
  }
  redraw();
}

/** Compares the server with the screen. What arrives in an empty list is shown at once: nothing
 *  can move under the pointer. */
async function look() {
  const page = await drawer(0);
  ({ counts, total } = page);
  for (const [key, show] of strict) {
    show(page.refusals.find((one) => one.key === key)?.estates ?? 0);
  }
  if (!items.size && page.estates.length) {
    page.estates.forEach(add);
    rest = total - page.estates.length;
    remember();
    fill(told, count(total, "annonce"));
    return;
  }
  // Some may have been sorted elsewhere, or be no longer online: they hide as many arrivals,
  // unless the whole drawer is on the screen.
  rest = Math.min(rest, beyond());
  before = Math.min(before, counts.new);
  const unknown = page.estates.filter((card) => !items.has(card.id)).length;
  const more = Math.max(beyond() - rest, rest > 0 ? 0 : unknown);
  const fresh = tab === "new" ? more : counts.new - before;
  if (stale) tell("Vos critères ont changé", tab, AGAIN);
  else if (fresh > 0) tell(count(fresh, "nouvelle annonce", "nouvelles annonces"), "new");
  else if (tab === "stock" && more > 0) tell(`${count(more, "annonce")} de plus`, tab);
  else {
    const read = page.estates.filter(isRead).length;
    const gone = goneFrom(page).length;
    if (read) tell(`Claude a lu ${count(read, "annonce")}`, tab, AGAIN);
    else if (gone) tell(`${count(gone, "bien n'est", "biens ne sont")} plus ici`, tab, AGAIN);
  }
}

/** Those still to sort on the screen that the drawer no longer holds: withdrawn by their site, or
 *  judged otherwise. Only known when it comes whole. */
function goneFrom({ estates }) {
  if (estates.length < total) return [];
  const there = new Set(estates.map((card) => card.id));
  const left = ({ card, saved, wanted }) => !saved && !wanted && !there.has(card.id);
  return [...items.values()].filter(left);
}

/** Whether Claude has weighed this property since it was drawn, still to sort. */
function isRead({ id, verdict }) {
  const item = items.get(id);
  return Boolean(item) && !item.wanted && verdict.summary
    && verdict.summary !== item.card.verdict.summary;
}

/** The link stays in place as long as it leads there: a click on it may be half done. */
function tell(words, drawer, way = "Afficher") {
  notices.dataset.news = drawer;
  const address = here({ tab: drawer, since: drawnAt });
  const there = news.querySelector("a");
  if (there?.getAttribute("href") === address && there.textContent === way) {
    write(news.querySelector("span"), words);
  } else {
    fill(news, h("p", { class: "pill" }, h("span", {}, words), link(address, way, "small")));
  }
}

/** What was told is on the screen now, or in the count of those that follow. */
function untell() {
  delete notices.dataset.news;
  fill(news);
}

// --- What goes with the list ---

const done = () => beyond() === 0 && [...items.values()].every((item) => item.wanted);

/** The counts and, after the last row, the rest of the list or what to do next. */
function redraw() {
  for (const [name, badge] of Object.entries(badges)) fill(badge, number(counts[name]));
  badges.new.classList.toggle("new", counts.new > 0);
  const others = beyond();
  const next = others > 0
    ? button(null, ["Voir la suite", h("span", {}, number(others))], more)
    : done() && status && ending();
  if ((next ? next.textContent : "") !== foot.textContent) refill(foot, next);
}

const LIST = new Intl.ListFormat("fr");

/** Nothing to sort any more, or nothing yet: why, and what to do. The sites that could not be read
 *  are named, for the user would look for the fault in the search. */
function ending() {
  if (because && counts.discarded > 0) {
    const left = `Il reste ${count(counts.discarded, "annonce écartée", "annonces écartées")}`;
    const title = items.size
      ? "Tout est trié pour ce critère"
      : "Aucune annonce écartée à cause de ce seul critère";
    return empty("sign", title, `${left} pour d'autres raisons.`,
      link(here(), "Voir toutes les annonces écartées"));
  }
  const { alive, lacks, sentence, starting, looked, next, sites, unread } = status;
  const paused = status.status === "paused";
  const busy = sites.length > 0 && (starting || status.searching);
  const nothing = Object.values(counts).every((many) => many === 0);
  const wider = link(searchPage("radius"), "Élargir ma recherche");
  const other = ["new", "stock"].find((one) => one !== tab && counts[one] > 0);
  let [, title] = TABS[tab];
  let text = [busy ? "Scout cherche en ce moment." : next];
  let ways = [other &&
    link(here({ tab: other }), `${DRAWERS[other]} : ${count(counts[other], "annonce")}`)];
  if (!alive || paused || lacks) {
    title = !alive ? "Scout est arrêté" : paused ? "Scout est en pause" : "Scout ne cherche rien";
    text = [sentence]; // it says how to start again, or when
    if (alive && (paused || lacks === "search")) {
      const more = paused ? ["/etat", "Voir l'état de Scout"] : ["/recherche", "Ma recherche"];
      ways.push(link(...more));
    } else if (alive) ways.push(link("/sources", "Voir les sources"));
  } else if (busy && (nothing || !looked)) {
    title = looked ? "Recherche en cours" : "Première recherche en cours";
    const all = LIST.format(sites);
    text = [`Scout parcourt ${all} : comptez quelques minutes. Ce qui s'y trouve déjà se range`,
      "dans « Déjà en ligne ». Ce qui paraîtra ensuite arrivera dans « Nouvelles »."];
  } else if (nothing && unread.length) {
    const none = unread.length === sites.length;
    const lost = unread.length > 1 ? "n'ont pas pu être lus" : "n'a pas pu être lu";
    title = none ? "Aucun site n'a pu être lu" : "Aucune annonce à trier pour le moment";
    text.unshift(none
      ? "La page « Sources » dit ce qui arrive à chacun."
      : `${LIST.format(unread)} ${lost}.`);
    ways = [link("/sources", "Voir les sources"), !none && wider];
  } else if (nothing && !sites.length) { // the user has turned them off, for the alerts alone
    title = "Aucune annonce à trier pour le moment";
    ways = [link("/sources", "Voir les sources"), wider];
  } else if (nothing && looked) {
    title = "Aucune annonce à trier dans cette zone";
    ways = [wider];
  } else if (tab === "new" && other && !items.size) {
    title = "Rien de nouveau depuis votre recherche";
    text.unshift("Commencez par les annonces qui étaient déjà en ligne avant elle.");
    const many = counts.stock;
    const words = many > 1 ? `Trier ces ${number(many)} annonces` : "Trier cette annonce";
    ways = [link(here({ tab: "stock" }), words, "main")];
  }
  return empty(nothing ? "search" : "sign", items.size ? "Tout est trié" : title,
    text.filter(Boolean).join(" "), ways, items.size > 0 && link("/suivi", "Voir le suivi"));
}

/** On the first day, or once every search is stopped. */
const nothingAsked = (stopped) =>
  stopped
    ? empty("sign", "Votre recherche est arrêtée", "Scout ne cherche plus rien pour vous.",
        link("/recherche", "Reprendre ma recherche", "main"))
    : empty("search", "Dites à Scout ce que vous cherchez",
        "Une ville, un type de bien, un budget. Scout surveille ensuite les annonces pour vous.",
        link("/recherche", "Décrire ma recherche", "main"));

start(render, skeletonRows);
