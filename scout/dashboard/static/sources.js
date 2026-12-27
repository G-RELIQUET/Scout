/** « Sources »: where Scout looks. The networks, then the local agencies: how the site of each one
 *  is doing, what was asked of it, or why Scout does not read it.
 *
 * Those in trouble come first when a list opens. After that, a line never changes place: what is
 * new is written where it stands, and what has not changed is left alone. In an open group, an
 * agency that has gone to another one says so, and those that have come wait to be asked for.
 */
import {
  Refusal,
  api,
  attempt,
  button,
  clock,
  count,
  dated,
  day,
  empty,
  fill,
  h,
  icon,
  number,
  onStatus,
  outside,
  path,
  problem,
  refill,
  refreshStatus,
  reload,
  say,
  shape,
  start,
  time,
  write,
} from "/static/base.js";

const rows = new Map(); // the networks, by key: `{ site, show }`
let near = null; // the local agencies, as the API last gave them: `{ enabled, agencies }`
let showNear = () => {}; // writes them again: `showNear(answer)`
let searchless = false; // the user has not said what to look for
const overview = h("p", { class: "text" });

const PATIENCE = 10_000;

/** Its value or its error: each list is shown even when the other one does not come. */
function settled(answer) {
  const late = new Refusal(0, "Cette liste se fait attendre. Réessayez dans un instant.");
  const limit = new Promise((_, refuse) => setTimeout(refuse, PATIENCE, late));
  return Promise.race([answer, limit]).then((value) => ({ value }), (error) => ({ error }));
}

async function render(main) {
  const both = [api("/sources"), api("/agencies")].map(settled);
  const [sites, agencies] = await Promise.all(both);
  if (sites.error && agencies.error) throw sites.error;
  const held = main.contains(document.activeElement) && document.activeElement.id;
  rows.clear();
  near = null;
  const isNew = sites.value?.length === 0 && !agencies.value?.agencies.length;
  fill(main,
    h("h1", {}, "Sources"),
    isNew
      ? empty("sign", "Aucun site pour l'instant", [
          "Scout les ajoute la première fois qu'il est lancé. Dans un terminal, tapez ",
          h("code", {}, "scout run"),
          " : ils apparaîtront ici tout seuls.",
        ])
      : [
          overview,
          part("Réseaux", "/sources", drawNetworks, sites),
          part("Agences locales", "/agencies", drawAgencies, agencies),
        ],
    portals(),
  );
  sumUp();
  if (held) document.getElementById(held)?.focus(); // its switch was made anew
}

/** One of the two lists, or what went wrong with it. To try again leaves the other one alone. */
function part(name, address, draw, first) {
  const title = h("h2", { tabindex: -1 }, name);
  const body = h("div", { class: "stack" });
  const show = ({ value, error }) => fill(body, error ? problem(error, retry) : draw(value));
  const retry = (event) => attempt(event.currentTarget, async () => {
    const answer = await settled(api(address));
    show(answer);
    sumUp();
    (answer.error ? body.querySelector("button") : title).focus();
  });
  show(first);
  return h("section", { class: "stack" }, title, body);
}

const ALL_OFF =
  "Tous les sites sont éteints : Scout n'a nulle part où chercher. Rallumez-en au moins un.";

/** The sentence at the top. True when nothing is read anywhere. */
function sumUp() {
  const agencies = near?.enabled ? near.agencies.filter((one) => one.site.enabled) : [];
  const local = agencies.filter((one) => one.standing === "read").map((one) => one.site);
  const networks = [...rows.values()].map(({ site }) => site).filter((site) => site.enabled);
  const read = [...networks, ...local];
  let words = inTotal(networks, local);
  if (!read.length) {
    words = noneRead(agencies.some((one) => one.standing === "new"));
  } else if (searchless && read.every((site) => !site.surveyed_at && !site.problem)) {
    // Before the first pass, « sans problème » would say more than Scout knows.
    words = `${count(read.length, "site prêt", "sites prêts")}. Scout les consultera dès que` +
      " votre recherche sera réglée.";
  }
  redraw(overview, words);
  return words === ALL_OFF;
}

/** Nothing is read. That everything is off is only said when both lists have come. */
function noneRead(isComing) {
  if (!rows.size) return null;
  if (!near) return "Tous les réseaux sont éteints.";
  if (!isComing) return ALL_OFF;
  return "Tous les réseaux sont éteints. Scout n'a pas encore découvert les agences locales.";
}

function inTotal(networks, local) {
  const names = [
    networks.length > 0 && count(networks.length, "réseau", "réseaux"),
    count(local.length, "agence locale", "agences locales"),
  ];
  const all = local.length ? names.filter(Boolean).join(" et ") : count(networks.length, "site");
  const troubled = [...networks, ...local].filter((site) => site.problem).length;
  const some = `dont ${troubled} ${troubled < 2 ? "pose" : "posent"} problème`;
  return `Scout consulte ${all}, ${troubled ? some : "sans problème"} en ce moment.`;
}

// --- Without moving ---------------------------------------------------------------------------

/** Changes the page while what is under the pointer stays there, or else what has the focus, or
 *  what one is reading. The page keeps its length as far as one sees, and scrolls by as much as
 *  has grown above. After a click, `held` is what was clicked. */
function still(change, held = pointed()) {
  const main = document.getElementById("main");
  const top = (one) => one.getBoundingClientRect().top;
  // Its words may be written again: its line, at least, is still there.
  const places = [held, held?.closest("li")].filter(Boolean).map((one) => [one, top(one)]);
  main.style.minHeight = `${scrollY + innerHeight - main.offsetTop}px`;
  change();
  const [one, before] = places.find(([place]) => place.checkVisibility()) ?? [];
  if (one) scrollBy(0, top(one) - before);
}

/** Only what is in sight: on a phone, the pointer stays where the last tap was. */
function pointed() {
  const main = document.getElementById("main");
  const bar = document.querySelector(".top").offsetHeight;
  const words = "h1, h2, p, li, tr, summary, .tools";
  const isSeen = (one) => {
    const { top } = one.getBoundingClientRect();
    return top >= bar && top < innerHeight && one.checkVisibility();
  };
  const hovered = [...main.querySelectorAll(":hover")].at(-1);
  const isHeld = (one) => main.contains(one) && one.closest(words) && isSeen(one);
  return [hovered, document.activeElement].find(isHeld) ??
    [...main.querySelectorAll(words)].find(isSeen);
}

/** Someone may be reading what has not changed, or listening to it: it stays as it is. What has
 *  changed does not get shorter: nothing moves below it. */
function redraw(element, children) {
  const next = fill(h("div"), children);
  if (next.textContent === element.textContent) return;
  const { height } = element.getBoundingClientRect();
  if (element.textContent) element.style.minHeight = `${height}px`;
  refill(element, [...next.childNodes], () =>
    element.closest("li") ?? element.closest("section")?.querySelector("h2"));
}

// These heights were right for the width that the window had.
addEventListener("resize", () => {
  for (const one of document.querySelectorAll("main, main [style]")) one.style.minHeight = "";
});

// --- One site ---------------------------------------------------------------------------------

const GONE_OFF = "Les annonces déjà trouvées restent dans vos listes.";
const NEXT = "à son prochain passage";

/** In trouble first, those that the user has turned off last. */
const rank = (site) => (!site.enabled ? 2 : site.problem ? 0 : 1);
const inOrder = (one, other) => rank(one) - rank(other);

function drawNetworks(sites) {
  rows.clear();
  const network = (site) => {
    const show = (now) => {
      rows.set(site.key, { site: now, show });
      made.show(now);
    };
    const made = row(site, { id: `site-${site.key}`, level: 3, take: show });
    show(site);
    return made.element;
  };
  return [
    h("p", { class: "soft" }, "Éteignez un site pour que Scout n'y cherche plus."),
    h("ul", { class: "sites" }, sites.toSorted(inOrder).map(network)),
  ];
}

/** A site that Scout reads: its switch, its name, how it is doing, and the rest folded.
 *
 * - `level` is that of its title. An agency also has a `town`, null when it is not known.
 * - `take(site)` gets the answer of the server when the user has turned it on or off.
 * - `show(site, left)` writes what is new of it. `left`: why Scout does not read it any more.
 */
function row(first, { id, level, town, take }) {
  const { key, label } = first;
  const isAgency = town !== undefined;
  // In trouble when the list opens, all is said in sight. Later, the line would push the others.
  const isWhole = first.enabled && Boolean(first.problem);
  const whole = town ? `${label}, ${town}` : label;
  const state = h("div", { class: "state", id: `${id}-state` });
  const toggle = h("input", {
    id,
    type: "checkbox",
    role: "switch",
    class: "switch",
    "aria-label": `Consulter ${whole}`,
    "aria-describedby": state.id,
    onchange: () => turn(toggle, first, take),
  });
  const rest = more(first, { level: level + 1, whole, isAgency, isWhole });
  const show = (site, left = null) => {
    toggle.checked = site.enabled;
    redraw(state, left ?? [signed(signOf(site), ...stateOf(site, isAgency)),
      isWhole && site.enabled && explain(site)]);
    rest.show(site);
  };
  show(first);
  const name = h(`h${level}`, { class: "name" }, h("label", { for: id }, label), inTown(town));
  return { element: h("li", { tabindex: -1 }, toggle, name, state, rest.element), show };
}

const inTown = (town) => town && h("span", { class: "town" }, ` ${town}`);

let changes = 0; // made by the user: what was asked before one, or during it, is out of date

async function put(address, enabled) {
  changes += 1;
  try {
    return await api(address, { method: "PUT", body: { enabled } });
  } finally {
    changes += 1;
  }
}

async function turn(toggle, { key, label }, take) {
  const enabled = toggle.checked;
  const done = await attempt(toggle, async () => {
    const site = await put(`/sources/${key}`, enabled);
    still(() => take(site), toggle);
    refreshStatus(); // the top bar counts it, or no longer does
    if (sumUp()) say(ALL_OFF);
    else if (!enabled) say(`Scout ne consulte plus ${label}.${site.online ? ` ${GONE_OFF}` : ""}`);
    else say(`Scout consultera ${label} ${waits(site) ? "dès qu'il le pourra" : NEXT}.`);
  });
  if (!done) toggle.checked = !enabled;
}

/** Whether the site is still left alone: it refused, or said when to come back. */
const waits = (site) => Date.parse(site.paused_until) > Date.now();

/** The sign of its state: the finding, which colours it, then the picture. */
function signOf({ enabled, problem, status, surveyed_at }) {
  if (!enabled) return ["off", "remove"];
  if (problem) return status === "paused" ? ["pause", "pause"] : ["trouble", "alert"];
  return surveyed_at ? ["met", "met"] : ["unknown", "unknown"];
}

/** What matters first, then the rest in grey: on a single line, where the window is wide. The rest
 *  is as large when it is alone, or the line would not be as high as it may become. */
const signed = ([finding, picture], main, rest) =>
  h("p", { class: "line" },
    finding && h("span", { class: "sign", data: { finding }, "aria-hidden": "true" },
      icon(picture)),
    h("span", { class: "words" },
      main && h("span", {}, main),
      rest && h("span", { class: ["soft", main && "small"] }, " ", rest),
    ),
  );

/** How a site is doing: what matters, then the rest. */
function stateOf(site, isAgency) {
  const e = isAgency ? "e" : "";
  if (!site.enabled) {
    return [`Éteint${e} : Scout n'y cherche plus rien.`, site.online > 0 && GONE_OFF];
  }
  if (site.problem) return [site.problem, nextTry(site)];
  if (!site.surveyed_at) return [`Pas encore consulté${e}.`];
  return [inTheZone(site), [onTheSite(site), ` Consulté${e} `, time(site.surveyed_at), "."]];
}

function nextTry(site) {
  if (waits(site)) return ["Prochain essai ", time(site.paused_until), "."];
  return site.status === "paused" ? "Scout réessaiera à son prochain passage." : null;
}

/** How many listings Scout has of it, and how much of the zone it has read there. */
function inTheZone({ online, progress }, none = "Aucune annonce") {
  const found = online ? count(online, "annonce") : none;
  const part = progress !== null && `, lue à ${progress} % pour l'instant`;
  return `${found} dans votre zone${part || ""}.`;
}

function onTheSite({ listed, unplaced }) {
  const aside = unplaced > 0 && `${number(unplaced)} ${leftAside(unplaced)}`;
  if (listed === null) return aside && `${aside}.`;
  return `${number(listed)} sur tout le site${aside ? `, dont ${aside}` : ""}.`;
}

const leftAside = (some) => `${some < 2 ? "laissée" : "laissées"} de côté`;

/** In trouble: all that there is to say of it. */
function explain(site) {
  if (!site.problem) return null;
  const last = !site.surveyed_at
    ? "Scout n'a encore jamais pu le consulter."
    : ["Dernière visite réussie ", time(site.surveyed_at), " : ",
        inTheZone(site, "aucune annonce"), " ", onTheSite(site)];
  return [
    site.status === "paused" && h("p", { class: "small" },
      "Certains sites ne veulent pas de robot : Scout respecte leur choix et continue avec les" +
      " autres."),
    h("p", { class: "small soft" }, last),
  ];
}

// --- The rest of it, folded ----------------------------------------------------------------------

/** Made when the user opens it. `show(site)` writes what is new, as long as it is open. */
function more(first, { level, whole, isAgency, isWhole }) {
  let site = first;
  const inside = h("div", { class: "stack" });
  const notes = h("div", { class: "stack" });
  const journal = journalOf(first);
  const show = (now) => {
    site = now;
    if (element.open) redraw(notes, [!isWhole && explain(site), notesOf(site, isAgency)]);
  };
  const open = () => {
    if (!element.open) return;
    if (!inside.firstChild) {
      fill(inside, notes, h(`h${level}`, {}, "Ce que Scout a demandé à ce site"), journal.element);
    }
    show(site);
    journal.load();
  };
  const element = h("details", { ontoggle: open },
    h("summary", {}, h("span", {}, "Détails"),
      h("span", { class: "hidden-text" }, ` : ${whole}`)),
    inside,
  );
  return { element, show };
}

/** What the user may want to know of a site, beyond its line. */
function notesOf(site, isAgency) {
  const { unplaced, progress } = site;
  const one = unplaced === 1;
  return [
    progress !== null && !site.problem &&
      `Ce site se lit commune par commune : Scout a lu ${progress} % de votre zone pour` +
      " l'instant. Il continue à chaque passage, sans dépasser sa limite de pages par jour.",
    unplaced > 0 &&
      `${count(unplaced, "annonce")} de ce site ${one ? "est" : "sont"} ${leftAside(unplaced)}` +
      ` : Scout n'a pas reconnu ${one ? "sa" : "leur"} commune.`,
    site.reserve,
    `Pages ouvertes ces dernières 24 heures : ${number(site.pages_today)}. Scout s'arrête à` +
      ` ${number(site.pages_limit)}, pour ne pas gêner le site.`,
    isAgency
      ? ["Son site : ", toSite(site.home, site.key), "."]
      : `Types de biens publiés : ${site.kinds.join(", ")}.`,
  ].filter(Boolean).map((words) => h("p", {}, words));
}

const SOME = 15;
const MOST = 200;

/** What was asked of the site, read each time that the user opens it. */
function journalOf(site) {
  const element = h("div", { class: "stack", tabindex: -1 });
  const read = (limit) => api(path(`/sources/${site.key}/requests`, { limit }));
  const load = async () => {
    const again = element.contains(document.activeElement);
    try {
      const requests = await read(SOME);
      fill(element, table(requests, site), requests.length === SOME && rest());
    } catch (error) {
      fill(element, problem(error, load));
    }
    if (again) element.focus(); // the button of the retry is gone
  };
  // The button leaves its place to the lines that it brings, and the focus to the first.
  const rest = () => {
    const onclick = (event) => attempt(event.currentTarget, async () => {
      fill(element, table(await read(MOST), site));
      const lines = [...element.querySelectorAll("tr[tabindex]")];
      (lines[SOME] ?? lines.at(-1)).focus({ preventScroll: true });
    });
    return h("div", { class: "row" },
      button("small", "Voir plus de demandes", onclick));
  };
  return { element, load };
}

/** The last first, day by day. */
function table(requests, site) {
  if (!requests.length) return h("p", { class: "soft" }, "Rien pour l'instant.");
  const title = (name) => h("th", { scope: "col" }, name);
  const days = Object.groupBy(requests, (one) => day(one.sent_at));
  return h("table", { class: "table small", "aria-label": `Demandes à ${site.label}` },
    h("thead", {}, h("tr", {}, ["Heure", "Demande", "Réponse et durée"].map(title))),
    Object.entries(days).map(([name, found]) =>
      h("tbody", {},
        h("tr", {}, h("th", { scope: "rowgroup", colspan: 3 }, name)),
        found.map(line),
      ),
    ),
  );
}

const line = (request) =>
  h("tr", { tabindex: -1 },
    h("td", {}, time(request.sent_at, clock)),
    h("td", {}, request.purpose_label),
    h("td", {},
      answerOf(request),
      request.status >= 400 && h("small", { class: "soft" }, ` ${request.status}`),
      request.seconds !== null && ` ·\u00a0${lasted(request.seconds)}`,
    ),
  );

const lasted = (seconds) => (seconds < 1 ? "moins de 1\u00a0s" : `${number(seconds)}\u00a0s`);

const REFUSALS = [401, 403, 407, 429, 451];
const LONGEST = 6 * 60_000; // Scout gives up after five minutes

/** The code of the answer, in words. */
function answerOf({ purpose, status, sent_at, seconds }) {
  if (status === null) {
    const goesOn = seconds === null && Date.now() - Date.parse(sent_at) < LONGEST;
    return goesOn ? "en cours" : "sans réponse";
  }
  if (REFUSALS.includes(status)) return "refusé";
  if (status === 404 || status === 410) return purpose === "page" ? "page disparue" : "introuvable";
  if (status === 304) return "rien de changé";
  if (status < 300) return "répondu";
  if (status < 400) return "renvoyé ailleurs";
  return status < 500 ? "pas compris" : "site en panne";
}

// --- The local agencies ----------------------------------------------------------------------

const A_DOZEN = 12; // agencies: beyond, a field helps to find one
const AT_FIRST = 30; // found: the others are one click away

const GO = "Ces sites-là, vous pouvez aller les voir vous-même.";

/** What Scout made of the site of an agency.
 *
 * - `name` and `why` are the title of its group, folded. `go`: what the user can do, unfolded.
 * - `told` says it of one agency, among others that have another fate.
 * - `left`: it was in another group, open, and has just come to this one. It fits on a line.
 */
const STANDINGS = {
  read: { name: "Lues par Scout", sign: ["met", "met"], left: "Scout lit maintenant son site." },
  new: {
    name: "À découvrir",
    why: "Scout les découvre petit à petit, les plus proches d'abord.",
    go: "En attendant, vous pouvez aller voir leurs sites vous-même.",
    sign: ["unknown", "unknown"],
    told: "Scout n'a pas encore découvert son site.",
    left: "De nouveau à découvrir.",
  },
  conditions: {
    name: "Leurs conditions l'interdisent",
    why: "Scout ne lit pas un site contre ses conditions, ni sans les connaître.",
    go: GO,
    sign: ["pause", "pause"],
    left: "Ses conditions l'interdisent.",
  },
  refused: {
    name: "Refusent les robots",
    why: "Scout respecte leur choix.",
    go: GO,
    sign: ["pause", "pause"],
    told: "Son site refuse les robots : Scout respecte ce choix.",
    left: "Refuse les robots.",
  },
  unreadable: {
    name: "Aucun bien trouvé",
    why: "Scout n'y trouve aucun bien à vendre qu'il sache lire.",
    go: `Certaines ont peut-être tout vendu. ${GO}`,
    sign: ["unknown", "unknown"],
    told: "Scout n'y trouve aucun bien à vendre qu'il sache lire.",
    left: "Aucun bien trouvé.",
  },
  silent: {
    name: "Ne répondent pas",
    why: "Leur site ne répond pas, ou leur adresse mène ailleurs. Scout y revient chaque semaine.",
    go: GO,
    sign: ["off", "remove"],
    told: "Son site ne répond pas, ou son adresse mène ailleurs. Scout y revient chaque semaine.",
    left: "Ne répond pas.",
  },
};

/** Its place in the page, then `showNear` for all that comes after. */
function drawAgencies(first) {
  const toggle = h("input", {
    id: "agencies",
    type: "checkbox",
    role: "switch",
    class: "switch",
    onchange: () => turnAll(toggle),
  });
  const about = h("p", { class: "text" });
  const groups = Object.entries(STANDINGS).map(([standing, words]) => group(standing, words));
  const folded = h("div", { class: "groups" }, groups.map((one) => one.element));
  const search = finder((isLooking) => {
    folded.hidden = isLooking;
  });

  const places = [search.field, folded, search.results];
  showNear = (answer) => {
    const isOnThem = places.some((one) => one.contains(document.activeElement));
    near = answer;
    const { enabled, agencies } = answer;
    const known = new Map(agencies.map((one) => [one.site.key, one]));
    const isTouring = agencies.some((one) => one.standing === "new");
    const isShown = enabled && agencies.length > 0;
    toggle.checked = enabled;
    redraw(about, isShown ? null : noneOf(enabled));
    about.hidden = isShown;
    search.show(isShown, known);
    folded.hidden = !isShown || search.isLooking();
    for (const one of groups) one.show(known, isTouring);
    // All gone at once: turned off in another tab, or none is near any more.
    if (isOnThem && !document.activeElement.checkVisibility()) toggle.focus({ preventScroll: true });
  };
  showNear(first);

  return [
    h("p", { class: "text" },
      "Scout cherche aussi sur les sites des agences proches de vos recherches, quand leurs" +
      " conditions le permettent."),
    h("div", { class: "tools" },
      h("label", { class: "all" }, toggle, h("span", {}, "Consulter les agences locales")),
      search.field,
    ),
    about,
    folded,
    search.results,
    h("p", { class: "small soft" },
      "Annuaire des agences : © ",
      toSite("https://www.openstreetmap.org/copyright", "les contributeurs d'OpenStreetMap")),
  ];
}

/** Why there is no agency to show. */
function noneOf(enabled) {
  if (!enabled) {
    return "Vous avez éteint les agences locales : Scout ne consulte plus leurs sites." +
      ` ${GONE_OFF}`;
  }
  if (searchless) {
    return ["Scout cherchera les agences proches dès que ",
      h("a", { href: "/recherche" }, "votre recherche"), " sera réglée."];
  }
  return "Scout ne connaît pour l'instant aucune agence locale près de vos recherches. Son" +
    " annuaire est tenu par des bénévoles : il en manque.";
}

async function turnAll(toggle) {
  const enabled = toggle.checked;
  const done = await attempt(toggle, async () => {
    const answer = await put("/agencies", enabled);
    still(() => showNear(answer), toggle);
    refreshStatus();
    if (sumUp()) say(ALL_OFF);
    else if (!enabled) say(noneOf(false));
    else if (near.agencies.length) say(`Scout consultera les agences locales ${NEXT}.`);
    else say("Scout consultera les agences locales dès qu'il en connaîtra près de vos recherches.");
  });
  if (!done) toggle.checked = !enabled;
}

/** The agencies that Scout treats alike. Its lines only exist while it is open. */
function group(standing, { name, why, go }) {
  const total = h("span", { class: "count" });
  const about = h("span", { class: "told small soft" });
  const list = lines(standing, (one) =>
    (one?.standing === standing ? reasonOf(one) : leftFor(one)));
  const none = h("p", { class: "soft" }, "Aucune pour l'instant.");
  let mine = [];
  let isPlaced = false; // there has been an agency to show, in this group or in another
  const draw = () => {
    list.add(standing === "read" ? mine.toSorted((a, b) => inOrder(a.site, b.site)) : mine);
    none.hidden = mine.length > 0;
  };

  const element = h("details", {
    data: { standing },
    ontoggle: () => {
      list.clear();
      if (element.open) draw();
    },
  },
    // Folded, the page may get shorter than what one sees of it.
    h("summary", { onclick: () => still(() => {}, element) }, h("h3", {}, name), total, about),
    h("div", { class: "stack" }, go && h("p", { class: "soft" }, go), none, list.element),
  );

  const show = (known, isTouring) => {
    mine = [...known.values()].filter((one) => one.standing === standing);
    write(total, number(mine.length));
    redraw(about, why ?? howRead(mine.map((one) => one.site)));
    // During the first tour each group has its place, even empty. Later, one comes at the end.
    if (!isPlaced) element.hidden = !mine.length && !isTouring;
    else if (mine.length && element.hidden) {
      element.hidden = false;
      element.parentElement.append(element);
    }
    isPlaced ||= known.size > 0;
    if (!element.open) return;
    if (list.isEmpty()) draw(); // the first ones have no line to push
    list.show(known);
    const come = mine.filter((one) => !list.has(one));
    list.offer(come, `Voir ${count(come.length, "agence")} de plus`);
  };
  return { element, show };
}

/** What to know of those that are read, before one looks at each of them. */
function howRead(sites) {
  const off = sites.filter((site) => !site.enabled).length;
  const on = sites.filter((site) => site.enabled);
  const troubled = on.filter((site) => site.problem).length;
  const coming = on.filter((site) => !site.problem && !site.surveyed_at).length;
  const told = [
    troubled > 0 && `${troubled} ${troubled < 2 ? "pose" : "posent"} problème en ce moment.`,
    coming > 0 && `${coming} pas encore ${coming < 2 ? "consultée" : "consultées"}.`,
    off > 0 && `${off} ${off < 2 ? "éteinte" : "éteintes"} par vous.`,
  ].filter(Boolean);
  return told.join(" ") || "Scout y cherche les biens à vendre, comme sur les réseaux.";
}

/** Agencies, then a button for those that wait: it leaves its place to them, and the focus to the
 *  first. `told(one)` says what is to be known of one that Scout does not read, and what became
 *  of one that is no longer there. */
function lines(place, told) {
  const shown = new Map(); // by key: what writes it again
  const list = h("ul", { class: "sites" });
  let waiting = [];
  const add = (some) => {
    const made = some.map((one) => {
      const { element, show } = agency(one, place, told);
      shown.set(one.site.key, show);
      return element;
    });
    list.append(...made);
    return made[0];
  };
  const offer = (some, words) => {
    const isHeld = next === document.activeElement;
    waiting = some;
    next.hidden = !some.length;
    if (some.length) write(next, words);
    else if (isHeld) list.lastElementChild?.focus({ preventScroll: true });
  };
  const next = button("small", null, () => {
    add(waiting).focus({ preventScroll: true });
    offer([]);
  }, { hidden: true });
  return {
    element: h("div", { class: "lines" }, list, h("div", { class: "next" }, next)),
    has: (one) => shown.has(one.site.key),
    isEmpty: () => !shown.size,
    show: (known) => {
      for (const [key, show] of shown) show(known.get(key));
    },
    clear: () => {
      shown.clear();
      fill(list);
      offer([]);
    },
    add,
    offer,
  };
}

/** One agency in a list: like a network when Scout reads its site, else with the way there. Its
 *  shape does not change afterwards, whatever becomes of it. */
function agency(first, place, told) {
  const { site, town } = first;
  if (first.standing === "read") {
    const id = `${place}-${site.key}`;
    const { element, show } = row(site, { id, level: place === "found" ? 3 : 4, town, take });
    const isRead = (one) => one?.standing === "read";
    return { element, show: (one) => show(one?.site ?? site, isRead(one) ? null : told(one)) };
  }
  const state = h("div", { class: "state" });
  const show = (one) => redraw(state, told(one));
  show(first);
  const name = h("p", { class: "name" }, toSite(site.home, site.label), inTown(town));
  return { element: h("li", { class: "away", tabindex: -1 }, name, state), show };
}

/** The user has turned this agency on or off. */
function take(site) {
  const agencies = near.agencies.map((one) => (one.site.key === site.key ? { ...one, site } : one));
  showNear({ ...near, agencies });
}

/** In its group, whose title says the rest: what is to be known of this agency only. */
function reasonOf({ standing, site, clause, notice, looked_at }) {
  if (standing === "new") return site.problem ? signed([], site.problem) : blank();
  const seen = [standing === "silent" ? "Dernier essai " : "Vérifié ", time(looked_at, dated), "."];
  if (standing !== "conditions") return signed([], null, seen);
  if (!clause) return signed([], NO_NOTICE, seen);
  return signed([], `« ${clause} »`, readIn(notice, looked_at));
}

/** Nothing to say yet. What comes of it later will not push the lines below. */
const blank = () => h("p", { class: "line", "aria-hidden": "true" }, "\u00a0");

const NO_NOTICE =
  "Mentions légales introuvables ou illisibles : Scout ne lit pas un site sans connaître ses" +
  " conditions.";
const readIn = (notice, looked_at) =>
  ["Lu dans ", notice ? toSite(notice, "ses mentions légales") : "ses conditions", " ",
    time(looked_at, dated), "."];

/** Among agencies that have other fates: its own, in full. One that Scout has begun to read since
 *  then only says so: its line was made without a switch. */
function fateOf(one) {
  if (!one || one.standing === "read") return leftFor(one);
  const { standing, site, clause, notice, looked_at } = one;
  const { sign, told } = STANDINGS[standing];
  if (standing === "new") return signed(sign, site.problem ?? told);
  if (standing !== "conditions") return signed(sign, told);
  if (!clause) return signed(sign, NO_NOTICE);
  return signed(sign, `Ses conditions l'interdisent : « ${clause} »`, readIn(notice, looked_at));
}

/** Where it has gone since its group was opened. */
const leftFor = (one) =>
  signed(one ? STANDINGS[one.standing].sign : ["off", "remove"],
    one ? STANDINGS[one.standing].left : "N'est plus près de vos recherches.");

// --- To find an agency ------------------------------------------------------------------------

/** The words alone, as `bare` does in french.py: « L'Haÿ-les-Roses » gives « l hay les roses ». */
const bare = (text) =>
  text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replaceAll("œ", "oe")
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
/** « St » is « saint », as in geo.py. */
const inFull = (text) => text.replace(/\bst(e?s?)\b/g, "saint$1");

/** A field, and the agencies whose name or town holds each of its words, the nearest first. They
 *  stay as they are until the user writes something else. `swap(isLooking)` hides the groups. */
function finder(swap) {
  const input = h("input", {
    id: "find",
    type: "search",
    placeholder: "Nom ou ville",
    autocomplete: "off",
    spellcheck: "false",
    oninput: () => still(look, field),
    onkeydown: (event) => {
      if (event.key !== "Escape" || !input.value) return;
      event.preventDefault();
      clear();
    },
  });
  const field = h("div", { class: "field", hidden: true },
    h("label", { for: "find" }, "Retrouver une agence"), input);
  // In the page before the user looks for one: a screen reader only says what enters it later.
  const told = h("p", { role: "status" });
  const go = h("p", { class: "soft" },
    "Les sites que Scout ne lit pas, vous pouvez aller les voir vous-même.");
  const list = lines("found", fateOf);
  const clear = () => {
    input.value = "";
    still(look, field);
    input.focus({ preventScroll: true });
    input.scrollIntoView({ block: "nearest" }); // however far down the list one was
  };
  const back = button("small", "Revenir à toutes les agences", clear);
  const results = h("div", { class: "stack" },
    h("div", { class: "row" }, told, back), go, list.element);
  const words = () => bare(input.value).split(" ").filter(Boolean);
  const isLooking = () => words().length > 0;

  function look() {
    const wanted = words();
    const isIn = ({ site, town }) => {
      const text = inFull(bare(`${site.label} ${town ?? ""}`));
      // « st » may also be how « Stella » begins.
      return wanted.every((word) => text.includes(word) || text.includes(inFull(word)));
    };
    const found = wanted.length ? near.agencies.filter(isIn) : [];
    list.clear();
    list.add(found.slice(0, AT_FIRST));
    const others = found.slice(AT_FIRST);
    list.offer(others, others.length < 2
      ? "Voir l'autre agence" : `Voir les ${others.length} autres agences`);
    go.hidden = found.every((one) => one.standing === "read");
    back.hidden = !wanted.length;
    results.classList.toggle("hidden-text", !wanted.length);
    swap(wanted.length > 0);
    write(told, !wanted.length ? "" : found.length
      ? `${count(found.length, "agence trouvée", "agences trouvées")}.`
      : "Aucune agence de ce nom, ni dans cette ville. L'annuaire est tenu par des bénévoles :" +
        " il en manque.");
  }

  let isUseful = false; // the field then stays: someone may be about to use it
  /** `isShown`: there are agencies, and they are on. */
  const show = (isShown, known) => {
    isUseful ||= known.size > A_DOZEN;
    field.hidden = !isShown || !isUseful;
    results.hidden = !isShown;
    list.show(known);
  };
  look();
  return { field, results, isLooking, show };
}

// --- The rest of the page ------------------------------------------------------------------

const toSite = (url, words) =>
  h("a", { class: "out", ...outside(url) },
    words, icon("out"), h("span", { class: "hidden-text" }, " dans un nouvel onglet"));

const portals = () =>
  h("section", { class: "stack" },
    h("h2", {}, "Pourquoi Leboncoin et SeLoger n'y sont pas"),
    h("p", { class: "text" },
      "Ces sites interdisent les robots : Scout ne les ouvre donc jamais. Dans une prochaine" +
      " version, il lira les alertes qu'ils vous envoient par e-mail, et une extension de" +
      " navigateur lui transmettra l'annonce que vous regardez."),
  );

/** What it waits for: a sentence, then a list. */
const shapes = () => [
  shape("min(34rem, 80%)"),
  h("div", { class: "skeleton", style: { height: "60vh" } }),
];

/** Every ten seconds. */
function follow(status) {
  if (searchless !== (status.lacks === "search")) {
    searchless = !searchless;
    still(() => {
      if (near) showNear(near);
      sumUp();
    });
  }
  if (status.silent) return;
  followNetworks(status);
  followAgencies(status);
}

let last = null;

/** During a pass, and once it has ended, the lines tell what came out of it. */
async function followNetworks({ runs, searching }) {
  if (!rows.size && near) return; // their list did not come: its button asks for it again
  const news = JSON.stringify(runs[0] ?? null);
  if (news === last && !searching) return;
  const isFirst = last === null;
  last = news;
  if (isFirst) return;
  const before = changes;
  const sites = await api("/sources").catch(() => null);
  // No answer, or one that a change made meanwhile has put out of date: again in ten seconds.
  if (!sites || changes !== before) {
    last = undefined;
    return;
  }
  if (sites.length !== rows.size || !sites.every((site) => rows.has(site.key))) {
    reload(document.getElementById("main"), render); // the first launch, or a new version
    return;
  }
  still(() => {
    for (const site of sites) rows.get(site.key).show(site);
    sumUp();
  });
}

const A_MINUTE = 60_000;
let asked = Date.now();

/** As long as there is none, or some to discover or to visit for the first time. Else once a
 *  minute. */
async function followAgencies({ status }) {
  if (!near) return;
  const isComing = ({ standing, site }) => site.enabled && !site.problem &&
    (standing === "new" || (standing === "read" && !site.surveyed_at));
  const { enabled, agencies } = near;
  const isMoving = status === "running" && enabled &&
    (!agencies.length || agencies.some(isComing));
  if (!isMoving && Date.now() - asked < A_MINUTE) return;
  const before = changes;
  const answer = await api("/agencies").catch(() => null);
  if (!answer || changes !== before) return; // again in ten seconds
  asked = Date.now();
  still(() => {
    showNear(answer);
    sumUp();
  });
}

start(render, shapes);
onStatus(follow);
