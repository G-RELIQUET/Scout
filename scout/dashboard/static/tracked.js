/** « Suivi »: the properties that the user kept, step by step. With `?choice=discarded`, those
 *  that the user discarded, to change one's mind.
 *
 * What leaves this list stays on the screen until the page is drawn again: nothing moves under
 * the pointer, and a mistake is mended on the spot. */

import {
  api, asked, attempt, button, dated, empty, euros, fill, h, icon, link, number, onOthers, path,
  refill, start, tellOthers,
} from "/static/base.js";
import {
  comesFrom, draft, estateRow, named, queue, reach, readOn, REFUSALS, skeletonRows, stepField, STEPS, wayBack,
  whereItIs,
} from "/static/estate.js";

const asks = asked("choice");
const choice = Object.hasOwn(STEPS, asks) || asks === "discarded" ? asks : null; // null: all steps
if (choice === "discarded") document.title = "Biens écartés · Scout";
else if (choice) document.title = `Suivi · ${STEPS[choice]} · Scout`;

const here = (step) => path("/suivi", { choice: step });

let counts = {}; // on the server, by choice
let searching = true; // for the user: else nothing can come here yet
// By id: { card, line, row, marks, moved, saved, last }. `saved` is the choice on the server, null
// once it is undone, and `last` the one before that.
const items = new Map();
const list = h("ol", { class: "rows" });
const foot = h("div", { class: "foot" });
const { leaving, recall, comeBack, again } = wayBack(list);
const inTurn = queue();

async function render(main) {
  const discarded = choice === "discarded";
  const title = h("h1", {}, discarded ? "Biens écartés" : "Suivi");
  const place = recall();
  const [searches] = await Promise.all([api("/searches"), extend(place?.rows)]);
  searching = searches.some((one) => one.active);
  tabs.hidden = !items.size && totalOf(counts) === 0 && !choice; // on the first day, five zeros
  const map = link("/carte?from=suivi", [icon("map"), "Carte"], "small");
  map.addEventListener("click", () => comesFrom(location.pathname + location.search));
  const head = discarded
    ? [link(here(), [icon("left"), "Retour au suivi"], "small back"), title]
    : [h("div", { class: "title" }, title, !tabs.hidden && map), tabs];
  fill(main, head, h("div", { onclick: leaving }, list, foot));
  redraw();
  if (place) comeBack(place);
}

const badges = {};
const tabs = h("nav", { class: "tabs", "aria-label": "Étapes" },
  Object.entries({ all: "Tous", ...STEPS }).map(([step, label]) => {
    const [href, current] = step === "all" ? [here(), !choice] : [here(step), step === choice];
    return h("a", { href, "aria-current": current ? "page" : null },
      label, " ", (badges[step] = h("span", { class: "count" })),
    );
  }),
);

// --- The list ---

/** Whether a property sorted this way has its place in the list. */
const belongs = (one) => (choice ? one === choice : Object.hasOwn(STEPS, one));
const totalOf = (counts) =>
  Object.entries(counts).reduce((sum, [one, many]) => sum + (belongs(one) ? many : 0), 0);

/** How many have their place in the list, and are not on the screen. */
const beyond = () =>
  Math.max(0, totalOf(counts) - [...items.values()].filter((item) => belongs(item.saved)).length);

async function read(offset) {
  const page = await api(path("/tracked", { choice, offset }));
  return { ...page, total: totalOf(page.counts) };
}

/** Adds the rows that follow. */
const extend = (least) =>
  inTurn(async () => {
    const page = await readOn(read, items, least);
    counts = page.counts;
    page.fresh.forEach(add);
  });

// Sorted in another tab of the browser, or its note changed there. The list is loaded again when a
// property has to enter it or to leave it, as soon as it can be seen. Else the rows stay, with the
// way to take back what was just done here.
onOthers(({ id, wanted, note }) => {
  const item = items.get(id);
  const now = wanted?.choice ?? null;
  if (item?.saved === now) {
    const { decision } = item.card;
    const { reason } = wanted ?? decision;
    Object.assign(decision, { note, reason, reason_label: REFUSALS[reason] });
    mark(item);
  } else if (!item && !belongs(now)) recount();
  else if (!document.hidden) again();
  else document.addEventListener("visibilitychange", again, { once: true });
});

const recount = () =>
  inTurn(async () => ({ counts } = await read(0))).then(redraw).catch(() => {});

async function more(event) {
  const end = list.lastElementChild;
  if (!(await attempt(event.currentTarget, () => extend()))) return;
  redraw();
  reach(end.nextElementSibling);
}

function add(card) {
  const moved = movedSince(card);
  const item = { card, moved, saved: card.decision.choice, last: card.decision.choice };
  // Said once: beside the price, or below it when it is news.
  item.row = estateRow(moved ? { ...card, previous_price: null } : card, ...changes(item));
  item.row.tabIndex = -1; // for the way back, see `comeBack`
  mark(item);
  item.line = h("li", { data: { id: card.id } }, item.row);
  list.append(item.line);
  items.set(card.id, item);
}

/** Writes in its row what `marks` says of a property, in place of what was there. */
function mark(item) {
  item.marks?.forEach((one) => one.remove());
  item.marks = marks(item.card, item.moved);
  item.row.querySelector(".facts").lastElementChild.before(...item.marks);
}

/** Whether its price changed since the user sorted it. */
const movedSince = ({ previous_price, price_changed_at, decision }) =>
  previous_price && new Date(price_changed_at) > new Date(decision.decided_at);

/** What changed since the user sorted it, why it was discarded, and how the note starts. */
function marks({ previous_price, price, price_changed_at, online, lost, decision }, moved) {
  const difference = price - previous_price;
  const words = `Prix ${difference < 0 ? "baissé" : "monté"} de ${euros(Math.abs(difference))}`;
  const tags = [
    moved && h("li", { class: ["tag", difference < 0 && "new"] },
      `${words} ${dated(price_changed_at)}`),
    !online && h("li", { class: "tag" }, lost ? "Pas revue depuis un mois" : "N'est plus en ligne"),
    decision.reason_label && h("li", { class: "tag" }, `Raison : ${decision.reason_label}`),
  ].filter(Boolean);
  return [
    tags.length > 0 && h("ul", { class: "marks" }, tags),
    decision.note && h("p", { class: "note" }, icon("note"), h("span", {}, decision.note)),
  ].filter(Boolean);
}

// --- Changing one's mind ---

/** Gives the new choice of a property, null to sort it again. True when it went well. */
async function change(item, wanted, button = null) {
  const action = () => save(item, wanted);
  const last = () => leave(item, wanted);
  const done = await attempt(button, () => inTurn(action, item.card.id, last));
  redraw();
  return done;
}

async function save(item, wanted) {
  if (!wanted) {
    // This list may be old: its note, and where it goes, may have changed since.
    const { card } = await api(`/estates/${item.card.id}`);
    item.drawer = card.drawer;
    item.card.decision.note = card.decision?.note ?? "";
  }
  const news = newsOf(item, wanted);
  const saved = await send(news);
  tellOthers({ ...news, note: saved?.note ?? news.note });
  if (wanted) counts[wanted] += 1;
  if (item.saved) counts[item.saved] -= 1;
  item.saved = wanted;
  item.last = wanted ?? item.last;
}

/** This page won't be there for the answer: the other tabs hear of it at once. */
function leave(item, wanted) {
  const news = newsOf(item, wanted);
  send(news).catch(() => {});
  tellOthers(news);
}

/** What the server and the other tabs have to know. See `tellOthers`. */
function newsOf({ card: { id, decision } }, choice) {
  const reason = choice === "discarded" ? decision.reason : null;
  return { id, wanted: choice && { choice, reason }, note: draft(id).get() ?? decision.note };
}

/** The server keeps its note when nothing was typed here since. Without a choice, it forgets the
 *  note, which then waits in this browser. */
async function send({ id, wanted, note }) {
  const typed = draft(id);
  if (!wanted && note) typed.set(note);
  const body = wanted && { ...wanted, note: typed.get() ?? undefined };
  const what = wanted ? { method: "PUT", body } : { method: "DELETE" };
  const saved = await api(`/estates/${id}/decision`, { ...what, keepalive: true });
  if (wanted) typed.clear();
  return saved;
}

/** The step of a property that was kept, and the way to undo a choice, then to give it again. The
 *  focus then goes to the row, never to the button that a second press would push. */
function changes(item) {
  const told = h("p", { class: "small soft", role: "status" });
  const step = choice !== "discarded" && steps(item, told);
  const place = h("div");
  const draw = () => {
    const again = choice === "discarded"
      ? ["not_met", "Écarter de nouveau"]
      : ["met", "Garder", "keep"];
    const [name, words, kind] = item.saved
      ? ["undo", "Remettre à trier", step && "small"]
      : again;
    if (step) step.hidden = !item.saved;
    fill(place, button(kind, [icon(name), words], async (event) => {
      if (!(await change(item, item.saved ? null : item.last, event.currentTarget))) return;
      const inside = place.contains(document.activeElement);
      draw();
      fill(told, !item.saved && whereItIs(item.drawer));
      if (inside) item.line.firstElementChild.focus({ preventScroll: true });
    }, { "aria-label": `${words} : ${named(item.card)}` }));
  };
  draw();
  return [step, place, told];
}

function steps(item, told) {
  const moved = async ({ target }) => {
    const wanted = target.value;
    if (await change(item, wanted)) fill(told, `Rangé dans « ${STEPS[wanted]} »`);
    else if (target.value === wanted) target.value = item.saved; // not changed since
  };
  return stepField(`Étape : ${named(item.card)}`, item.saved, moved);
}

// --- What goes with the list ---

/** The counts, then the rest of the list, or how a property gets here. */
function redraw() {
  const kept = Object.keys(STEPS).reduce((sum, step) => sum + counts[step], 0);
  for (const [step, badge] of Object.entries(badges)) fill(badge, number(counts[step] ?? kept));
  const { discarded } = counts;
  const others = discarded > 1
    ? `Voir les ${number(discarded)} biens que vous avez écartés`
    : "Voir le bien que vous avez écarté";
  const rest = beyond();
  refill(foot, [
    rest > 0 && button(null, ["Voir la suite", h("span", {}, number(rest))], more),
    !items.size && nothing(kept),
    choice !== "discarded" && discarded > 0 &&
      h("p", {}, h("a", { href: here("discarded") }, others)),
  ]);
}

function nothing(kept) {
  if (choice === "discarded") {
    return empty("sign", "Vous n'avez écarté aucun bien",
      "Quand vous en écartez un, il se range ici. Vous pouvez alors changer d'avis.");
  }
  if (kept) {
    return empty("sign", "Aucun bien à cette étape",
      "Pour en mettre un ici, changez son étape dans la liste ou sur sa fiche.",
      link(here(), "Voir tous les biens suivis"));
  }
  return empty("sign", "Vous ne suivez encore aucun bien",
    "Dans « Nouveautés », cliquez sur « Garder » : le bien arrive ici. Vous notez ensuite où"
      + " vous en êtes : à contacter, visite prévue, visité ou sans suite.",
    searching
      ? link("/", "Voir les nouveautés", "main")
      : link("/recherche", "Décrire ma recherche", "main"));
}

start(render, skeletonRows);
