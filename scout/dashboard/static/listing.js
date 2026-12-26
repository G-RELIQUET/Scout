/** One property: first what helps to decide, then all that Scout knows of it.
 *
 * On the server, the choice and the note are one thing: `decision`. They are sent one request
 * after the other. What is typed stays in this browser until the server has it: see `draft`. */

import {
  api, asked, attempt, button, clock, count, dated, drawing, euros, fill, h, icon, link, once,
  onOthers, path, percent, problem, start, tellOthers, write,
} from "/static/base.js";
import {
  cameFrom, draft, figures, lowered, mainReasons, meets, named, origin, photo, price, queue,
  reasonList, REFUSALS, sign, stepField, whereItIs,
} from "/static/estate.js";

const VERDICTS = {
  kept: ["met", "Scout vous la propose"],
  to_check: ["unknown", "Scout hésite"],
  discarded: ["not_met", "Scout l'écarte"],
};
const USUAL = "champ de l'annonce"; // where most facts come from

const id = Number(asked("id"));
const list = cameFrom();

function goBack(kind) {
  const href = list ?? (decision ? "/suivi" : "/");
  const words = href.startsWith("/suivi") ? "Retour au suivi" : "Retour aux nouveautés";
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
  const { card, listings, missing } = page;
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
      album(photos, card),
      fill(side,
        h("div", { class: "stack" },
          h("h1", {}, card.title),
          price(card),
          figures(card),
          h("div", { class: "small soft" }, listings.map(moves), h("p", {}, origin(card))),
          first && inShort(first, page.verdicts.length > 1),
        ),
        choice,
        place,
        h("div", { class: "stack" }, listings.map(wayOut)),
        h("div", { class: "field" },
          h("label", { for: "note" }, "Votre note"), note, noteState, noteTrouble),
      ),
      h("div", { class: "body" },
        verdicts.filter(Boolean).map((one, rank, all) => why(one, all.length > 1, rank > 0)),
        listings.map((one) => facts(one, several)),
        // Before Scout has read the page, it may well say it.
        card.opened && !card.unreadable && missing.length > 0 && toAsk(missing),
        listings.map((one) => description(one, several)),
        goBack(),
      ),
    ),
  );
  showChoice();
  showNote();
  saveNote(); // typed the last time, and not sent since
  if (location.hash === "#note") note.focus();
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
  if (total === 1) return h("div", { class: "album" }, stage);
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

/** In another tab, so that Scout stays open: a single one, even for a double click. The site is
 *  not told where the visit comes from. */
function wayOut({ source, url }) {
  const about = { class: "button", target: "_blank", rel: "noreferrer noopener" };
  const onclick = (event) => event.detail > 1 && event.preventDefault();
  return url && h("a", { ...about, href: url, onclick },
    icon("out"),
    h("span", {}, `Voir l'annonce sur ${source}`, h("small", {}, " dans un nouvel onglet")),
  );
}

// --- The choice ---

let decision = null; // on the server: { choice, reason, note }, or null when not sorted yet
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
    const body = { choice: wanted.choice, reason: wanted.reason, note: text ?? undefined };
    decision = await api(address, { method: "PUT", body, keepalive: true });
    if (text !== null) savedAt = new Date();
    if (typed.get() === text) typed.clear(); // else more was typed meanwhile
  } else {
    if (decision?.note) typed.set(text ?? decision.note); // forgotten there
    await api(address, { method: "DELETE", keepalive: true });
    decision = null;
  }
  const { choice, reason, note } = decision ?? {};
  tellOthers({ id, wanted: choice ? { choice, reason } : null, note });
}

// Sorted in another tab of the browser, or its note written there. This page may stay open for
// hours: it must not send again what is no longer true.
onOthers((news) => {
  if (news.id !== id) return;
  decision = news.wanted && { ...news.wanted, note: news.note };
  put(typed.get() ?? news.note ?? "");
  showChoice();
});

async function decide(button, wanted) {
  const leave = () => { // this page won't be there for the answer: the other tabs hear of it now
    save(wanted).catch(() => {});
    tellOthers({ id, wanted, note: typed.get() ?? decision?.note });
  };
  await attempt(button, () => inTurn(() => save(wanted), id, leave));
  showChoice();
  showNote();
}

const about = { class: "choice", role: "group", "aria-label": "Votre choix", tabindex: -1 };
const choice = h("div", about);
const place = h("p", { class: "small soft", role: "status" });

/** To sort, kept or discarded: each has its own actions. */
const ACTIONS = {
  open: () => [keep(), action(null, "not_met", "Écarter", { choice: "discarded" })],
  kept: () => [
    h("div", { class: "spread" }, h("p", { tabindex: -1 }, icon("met"), "Gardé"), back()),
    stepField("Étape", decision.choice, ({ target }) => decide(null, { choice: target.value })),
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

function facts(listing, several) {
  const { source, opened, unreadable, withdrawn_at } = listing;
  const one = ({ label, text, origin, quote }) =>
    h("div", {},
      h("dt", {}, label),
      h("dd", {}, text,
        origin !== USUAL && h("small", {}, ` ${origin}`),
        quote && h("q", {}, h("mark", {}, quote)),
      ),
    );
  return h("section", { class: "stack" },
    h("h2", {}, "Ce que dit l'annonce", several && ` (${source})`),
    withdrawn_at && h("p", {}, `Elle n'est plus en ligne depuis ${since(withdrawn_at)}.`),
    !opened && h("p", {}, "Scout n'a pas encore lu sa page. Il ne connaît que son adresse."),
    unreadable && h("p", {}, "Scout n'a pas pu lire sa page. Il ne connaît que son adresse :" +
      " ouvrez l'annonce pour en savoir plus."),
    h("dl", {}, listing.facts.map(one)),
  );
}

/** « hier », « le mardi 15 décembre »: today reads better as an hour. */
const since = (iso) => (dated(iso) === "aujourd'hui" ? clock(iso) : dated(iso));

/** What no field of the listing states. When its text speaks of it, the user reads the sentence:
 *  Scout does not conclude from a word. */
function toAsk(missing) {
  const silent = missing.filter((one) => !one.quote).map((one) => lowered(one.label));
  const told = missing.filter((one) => one.quote);
  const line = (title, ...words) =>
    h("li", {}, sign("unknown"), h("span", {}, h("b", {}, `${title} : `), words));
  return h("ul", { class: "reasons" },
    silent.length > 0 && line("Non précisé", `${silent.join(", ")}. À demander à l'agence.`),
    told.map(({ label, quote }) =>
      line(label, "à vérifier, le texte dit : ", h("q", {}, h("mark", {}, quote)))),
  );
}

const description = (listing, several) =>
  listing.description && h("section", { class: "stack" },
    h("h2", {}, "Description", several && ` (${listing.source})`),
    h("p", { class: "prose" }, listing.description),
  );

start(render);
