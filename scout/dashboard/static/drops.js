/** « Baisses de prix »: the homes that cost less than before, whichever listing says so. Below,
 *  those that Scout is not sure of: only the user can tell whether two listings are one home. */

import {
  api, attempt, button, count, empty, euros, fill, h, icon, link, notice, number, onOthers, onStatus,
  path, refill, refreshStatus, start, tellOthers,
} from "/static/base.js";
import {
  beats, comesFrom, draft, estateAddress, estateRow, heartOf, named, queue, reach, readOn,
  skeletonRows, STEPS, wayBack,
} from "/static/estate.js";

const items = new Map(); // the cards on the screen, by id
const list = h("ol", { class: "rows" });
const foot = h("div", { class: "foot" });
const top = h("div"); // what came since, and what waits for an answer below
const news = h("div", { role: "status" });
const { leaving, recall, comeBack, again } = wayBack(list);
const inTurn = queue();

let rest = 0; // on the server, after those on the screen
let doubts = [];
let answered = 0;
let told = false; // whether the server knows what this page has shown

async function render(main) {
  const place = recall();
  await extend(place?.rows);
  const asked = { class: "maybe", "aria-labelledby": "maybe", onclick: aside };
  const below = doubts.length > 0 && h("section", asked,
    h("h2", { id: "maybe", tabindex: -1 }, "Peut-être le même bien"),
    h("p", { class: "soft prose" }, "Une annonce a été retirée, puis une autre qui lui ressemble est"
      + " arrivée, moins chère. Scout n'en est pas sûr : à vous de le dire."),
    doubts.map(doubt),
  );
  fill(main,
    h("div", { class: "title" }, h("h1", {}, "Baisses de prix")),
    h("p", { class: "soft prose lead" }, "Parmi les biens à trier, ceux que vous gardez et ceux que"
      + " vous aviez trouvés trop chers."),
    news,
    top,
    h("div", { onclick: leaving }, list, foot, below),
  );
  redraw();
  if (place) comeBack(place);
  whenSeen(shown);
}

/** From a home that is not in the list: the way back leads here all the same. */
function aside(event) {
  if (event.target.closest("a")?.pathname === "/bien") comesFrom(location.pathname);
}

// --- The list ---

const read = (offset) => api(path("/drops", { offset }));

const extend = (least) =>
  inTurn(async () => {
    const page = await readOn(read, items, least);
    ({ rest, maybe: doubts } = page);
    page.fresh.forEach(add);
  });

async function more(event) {
  const end = list.lastElementChild;
  if (!(await attempt(event.currentTarget, () => extend()))) return;
  redraw();
  whenSeen(shown);
  reach(end.nextElementSibling);
}

function add(card) {
  const row = estateRow(card, isRefused(card) && button("small", "Toujours trop cher", refuse));
  row.tabIndex = -1; // for the way back, see `comeBack`
  const tags = h("ul", { class: "marks" });
  const facts = row.querySelector(".facts");
  facts.lastElementChild.before(h("p", { class: "says" }, card.says), tags);
  const told = h("p", { class: "small soft", role: "status" });
  if (!isRefused(card)) {
    facts.after(heartOf(card, () => love(card, told)));
    row.append(told);
  }
  // `saved`: what the server has, `home`: its name there.
  Object.assign(card, { told, saved: card.decision, home: card.id });
  mark(card, tags);
  list.append(h("li", { data: { id: card.id } }, row));
  items.set(card.id, card);
}

function mark(card, tags) {
  const all = marks(card);
  tags.hidden = !all.length;
  fill(tags, all.map(({ words, kind }) => h("li", { class: ["tag", kind] }, words)));
}

/** A heart keeps a home still to sort, and changes nothing else of one that is kept. */
async function love(card, told) {
  const before = card.decision;
  const wanted = { choice: before?.choice ?? "to_contact", loved: !before?.loved };
  const mine = { ...before, ...wanted };
  show(card, mine);
  const typed = draft(card.id); // before it is kept, a note waits in this browser
  const send = () => {
    const body = { ...wanted, note: typed.get() ?? undefined };
    const address = `/estates/${card.home}/decision`;
    return api(address, { method: "PUT", body, keepalive: true });
  };
  const tell = (note) => tellOthers({ id: card.home, wanted: { ...wanted, reason: null }, note });
  const save = async () => {
    const saved = await send();
    card.home = saved.id; // it may have been put with another one since this page was read
    card.saved = { ...mine, note: saved.note };
    typed.clear();
    tell(saved.note);
  };
  const leave = () => {
    tell(typed.get() ?? before?.note);
    send().then(typed.clear, () => {});
  };
  const done = await attempt(null, () => inTurn(save, card.id, leave));
  if (done) fill(told, !before && "Gardé. ", beats(wanted.loved));
  else if (card.decision === mine) show(card, card.saved); // no other click since
}

function show(card, decision) {
  const row = list.querySelector(`[data-id="${card.id}"] .estate`);
  card.decision = decision;
  row.querySelector(".heart").beat(decision?.loved);
  mark(card, row.querySelector(".marks"));
}

// Sorted in another tab of the browser. The list is read again when the home has to leave it, or
// was discarded: as soon as it can be seen.
onOthers(({ id, wanted, note }) => {
  const card = [...items.values()].find((one) => one.home === id);
  if (!card) return;
  if (isRefused(card) || ["discarded", "given_up"].includes(wanted?.choice)) return whenSeen(again);
  card.saved = wanted && { ...wanted, note };
  show(card, card.saved);
  fill(card.told); // what was said of its heart may be over
});

const isRefused = ({ decision }) => decision?.choice === "discarded";

/** Refused once more: from now on, it has to cost less than today to come back here. */
async function refuse({ currentTarget }) {
  const line = currentTarget.closest("li[data-id]");
  const id = Number(line.dataset.id);
  const wanted = { choice: "discarded", reason: "price" };
  const save = () => api(`/estates/${id}/decision`, { method: "PUT", body: wanted });
  if (!(await attempt(currentTarget, () => inTurn(save)))) return;
  tellOthers({ id, wanted, note: items.get(id).decision.note });
  items.delete(id);
  const said = h("p", { tabindex: -1, role: "status" });
  fill(line, said);
  fill(said, icon("met"), " C'est noté. Scout vous le remontrera s'il baisse encore.");
  said.focus();
  refreshStatus();
}

/** Whether it is news, where it stands for the user, then what else pleads for a better price. */
function marks(card) {
  const { is_new, decision, clues } = card;
  const refused = isRefused(card);
  return [
    is_new && { words: "Nouvelle baisse", kind: "new" },
    refused && { words: "Vous l'aviez trouvé trop cher" },
    decision && !refused && { words: `Suivi : ${STEPS[decision.choice].toLowerCase()}` },
    ...clues.map((words) => ({ words })),
  ].filter(Boolean);
}

function redraw() {
  refill(foot, [
    rest > 0 && button(null, ["Voir la suite", h("span", {}, number(rest))], more),
    !items.size && empty("sign", "Aucune baisse de prix pour l'instant",
      "Scout compare les prix à chaque passage. Quand un bien qui vous intéresse coûte moins"
        + " qu'avant, il arrive ici, même remis en vente sous une autre annonce. Il ne connaît que"
        + " les prix vus depuis son installation.",
      link("/", "Voir les nouveautés", "main")),
  ]);
  const left = doubts.length - answered;
  fill(top, left > 0 && items.size > 0 && notice("info",
    left > 1
      ? `${left} biens ressemblent à d'autres, retirés de la vente et plus chers.`
      : "Un bien ressemble à un autre, retiré de la vente et plus cher.",
    h("a", { href: "#maybe" }, "Est-ce le même ?")));
}

/** Runs it once somebody can see the page: it may have been opened in a tab behind. */
function whenSeen(action) {
  if (!document.hidden) return action();
  document.addEventListener("visibilitychange", action, { once: true });
}

/** What is on the screen is no longer news. The tags stay until the page is drawn again. Each home
 *  goes with its last drop shown here: one that came since is still news. */
async function shown() {
  const homes = [...items.values()]
    .filter((one) => one.is_new)
    .map(({ id, dropped_at }) => ({ id, dropped_at }));
  try {
    if (homes.length) await api("/drops/seen", { method: "POST", body: { homes } });
    await refreshStatus();
    told = true;
  } catch {
    // They stay news, in the menu too: the next visit tells it.
  }
}

// Those below « Voir la suite » are news too: they are counted in the menu, not announced here.
onStatus(({ new_drops }) => {
  if (!told || rest > 0) return;
  fill(news, new_drops > 0 && notice("new",
    new_drops > 1 ? `${number(new_drops)} nouvelles baisses de prix.` : "Une nouvelle baisse de prix.",
    button("small", new_drops > 1 ? "Les afficher" : "L'afficher", again)));
});

// --- Is it the same home? ---

function doubt({ now, was, listing_id, says, reasons }) {
  const said = h("p", { tabindex: -1, role: "status" });
  const title = `Est-ce le même bien ? ${named(was)}, puis ${named(now)}`;
  const side = (words, card) => h("div", {}, h("p", { class: "small soft" }, words), estateRow(card));
  const done = (...words) => {
    answered += 1;
    fill(said, words);
    fill(box, said);
    said.focus();
    redraw();
  };
  const same = async ({ currentTarget }) => {
    let home = null;
    const join = async () => {
      home = await api(`/estates/${was.id}/listings/${listing_id}`, { method: "PUT" });
    };
    if (!(await attempt(currentTarget, () => inTurn(join)))) return;
    done(icon("met"), " Réunis : une seule fiche, avec tous ses prix. ",
      h("a", { href: estateAddress(home.id) }, "Voir la fiche"));
    refreshStatus();
  };
  const two = async ({ currentTarget }) => {
    const part = () => api(`/estates/${now.id}/others/${was.id}`, { method: "POST" });
    if (!(await attempt(currentTarget, () => inTurn(part)))) return;
    done(icon("met"), " Ce sont deux biens. Scout ne vous le redemandera pas. ",
      h("a", { href: estateAddress(now.id) }, "Voir celui qui est en vente"));
  };
  const box = h("article", { class: "doubt", "aria-label": title },
    h("div", { class: "both" }, side("Avant, retiré de la vente", was), side("Aujourd'hui", now)),
    h("p", {}, h("b", {}, says), " si c'est le même bien.",
      reasons.length > 0 && ` En commun : ${reasons.join(", ")}.`),
    h("div", { class: "row" },
      button("main", "C'est le même bien", same),
      button(null, "Ce sont deux biens", two)),
  );
  return box;
}

start(render, skeletonRows);
