/** « Sources »: where Scout looks. The networks, then the local agencies: how the site of each one
 *  is doing, what was asked of it, or why Scout does not read it. Last, the big sites, which Scout
 *  never opens: the mailbox that their alerts come to, and what they give.
 *
 * Those in trouble come first when a list opens. After that, a line never changes place: what is
 * new is written where it stands, and what has not changed is left alone. In an open group, an
 * agency that has gone to another one says so, and those that have come wait to be asked for.
 */
import {
  Refusal,
  answerTo,
  api,
  ask,
  attempt,
  button,
  clock,
  confirmed,
  count,
  dated,
  day,
  empty,
  errorLine,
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
  teller,
  time,
  write,
} from "/static/base.js";

const rows = new Map(); // the networks, by key: `{ site, show }`
let near = null; // the local agencies, as the API last gave them: `{ enabled, agencies }`
let showNear = () => {}; // writes them again: `showNear(answer)`
let showServices = () => {}; // the same for the public services
let services = []; // the public services, as the API last gave them
let box; // the mailbox of the alerts, a `MailboxSent`. null: none. undefined: it did not come
let searchless = false; // the user has not said what to look for
let isStopped = false; // the loop does not run
let isMute = false; // it runs, but gives no more news
let isPaused = false; // it runs, and opens nothing for now
const overview = h("p", { class: "text" });
const tell = teller();

const PATIENCE = 10_000;

/** Its value or its error: each list is shown even when the other one does not come. */
function settled(answer) {
  const late = new Refusal(0, "Cette liste se fait attendre. Réessayez dans un instant.");
  const limit = new Promise((_, refuse) => setTimeout(refuse, PATIENCE, late));
  return Promise.race([answer, limit]).then((value) => ({ value }), (error) => ({ error }));
}

const lists = h("div"); // all but the big sites, which are never made anew: one may be typing there

async function render(main) {
  const before = changes;
  const all = [api("/sources"), api("/agencies"), api("/mailbox"), api("/services")].map(settled);
  const [sites, agencies, mailbox, asked] = await Promise.all(all);
  if (sites.error && agencies.error) throw sites.error;
  const held = main.contains(document.activeElement) && document.activeElement.id;
  rows.clear();
  near = null;
  services = [];
  showServices = () => {};
  const isNew = sites.value?.length === 0 && !agencies.value?.agencies.length;
  if (!main.contains(lists)) fill(main, lists, bigSites.element);
  if (changes === before) bigSites.show(mailbox);
  fill(lists,
    h("h1", {}, "Sources"),
    isNew
      ? empty("sign", "Aucun site pour l'instant", [
          "Scout les ajoute la première fois qu'il est lancé. Dans un terminal, tapez ",
          h("code", {}, "scout start"),
          " : ils apparaîtront ici tout seuls.",
        ])
      : [
          overview,
          wayToAlerts,
          part("Réseaux", "/sources", drawNetworks, sites),
          part("Agences locales", "/agencies", drawAgencies, agencies),
          part("Données publiques", "/services", drawServices, asked),
        ],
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

/** What whoever comes for the first time looks for, and does not see in the lists. */
const wayToAlerts = h("p", { class: "text", hidden: true },
  "Et Leboncoin, SeLoger, PAP ou Bien'ici ? Scout lit les alertes que ces sites vous envoient : ",
  h("a", { href: "#grands-sites", onclick: () => bigSites.guide() }, "brancher mes alertes"), ".");

/** The sentence at the top. True when nothing is read anywhere. */
function sumUp() {
  wayToAlerts.hidden = box !== null;
  const agencies = near?.enabled ? near.agencies.filter((one) => one.site.enabled) : [];
  const local = agencies.filter((one) => one.standing === "read").map((one) => one.site);
  const networks = [...rows.values()].map(({ site }) => site).filter((site) => site.enabled);
  const read = [...networks, ...local];
  let words = inTotal(networks, local);
  if (!read.length) {
    words = noneRead(agencies.some((one) => one.standing === "new"));
  } else if (searchless && read.every((site) => !site.surveyed_at && !site.problem)) {
    // Before the first pass, « sans problème » would say more than Scout knows.
    words = [`${count(read.length, "site prêt", "sites prêts")}. Scout les consultera dès que` +
      " votre recherche sera réglée.", ofAlerts("Il", "lit déjà")];
  }
  redraw(overview, words);
  return words === ALL_OFF;
}

/** No site is read. That Scout has nowhere to look is only said when all has come. */
function noneRead(isComing) {
  if (!rows.size) return null;
  if (!near) return ["Tous les réseaux sont éteints.", ofAlerts("Scout", "lit")];
  if (isComing) {
    return ["Tous les réseaux sont éteints. Scout n'a pas encore découvert les agences locales.",
      ofAlerts("Il", "lit")];
  }
  if (box === null) return ALL_OFF;
  return ["Tous les sites sont éteints.", ofAlerts("Scout", "lit seulement")];
}

/** One more sentence, when a mailbox is connected: « Il lit aussi vos alertes. » */
const ofAlerts = (who, reads) => box &&
  [` ${who} ${isWrong(box) ? CANNOT : box.read_at ? reads : "lira bientôt"} `, toAlerts(), "."];

const CANNOT = "n'arrive pas à lire";
const isWrong = (mailbox) => ["refused", "unreachable"].includes(mailbox?.status);
const toAlerts = () => h("a", { href: "#grands-sites" }, "vos alertes");

function inTotal(networks, local) {
  const names = [
    networks.length > 0 && count(networks.length, "réseau", "réseaux"),
    count(local.length, "agence locale", "agences locales"),
  ];
  const all = local.length ? names.filter(Boolean).join(" et ") : count(networks.length, "site");
  const troubled = [...networks, ...local].filter((site) => site.problem).length;
  // « Sans problème » would not hold.
  if (!troubled && isWrong(box)) return [`Scout consulte ${all}, mais ${CANNOT} `, toAlerts(), "."];
  const some = `dont ${troubled} ${troubled < 2 ? "pose" : "posent"} problème`;
  return [`Scout consulte ${all}, ${troubled ? some : "sans problème"} en ce moment.`,
    ofAlerts("Il", "lit aussi")];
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
  const words = "h1, h2, p, li, tr, summary, form, .tools";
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

async function change(address, options) {
  changes += 1;
  try {
    return await api(address, options);
  } finally {
    changes += 1;
  }
}
const put = (address, body) => change(address, { method: "PUT", body });

async function turn(toggle, { key, label }, take) {
  const enabled = toggle.checked;
  const done = await attempt(toggle, async () => {
    const site = await put(`/sources/${key}`, { enabled });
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
    const answer = await put("/agencies", { enabled });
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

// --- The public services ----------------------------------------------------------------------

/** What Scout asks around the homes. A line each: what it is for, what it sees, how it is. */
function drawServices(first) {
  const none = h("p", { class: "soft" },
    "Scout les ajoutera la prochaine fois qu'il sera lancé : ils apparaîtront ici.");
  const list = h("ul", { class: "sites services" });
  const lines = new Map(); // by key: `show(service)`
  const line = ({ key, name, use, sees }) => {
    const state = h("div", { class: "state", id: `service-${key}-state` });
    const about = h("p", { class: "about small soft", id: `service-${key}-about` },
      `${use} ${sees}`);
    const toggle = h("input", {
      id: `service-${key}`,
      type: "checkbox",
      role: "switch",
      class: "switch",
      "aria-label": `Interroger : ${name}`,
      "aria-describedby": `${state.id} ${about.id}`,
      onchange: () => turnService(toggle, { key, name }),
    });
    list.append(h("li", {}, toggle,
      h("h3", { class: "name" }, h("label", { for: toggle.id }, name)), state, about));
    return (service) => {
      toggle.checked = service.enabled;
      redraw(state, signed(...stateOfService(service)));
    };
  };
  showServices = (answer) => {
    services = answer;
    none.hidden = answer.length > 0;
    list.hidden = !answer.length;
    for (const service of answer) {
      if (!lines.has(service.key)) lines.set(service.key, line(service));
      lines.get(service.key)(service);
    }
  };
  showServices(first);
  return [
    h("p", { class: "soft" },
      "Des services publics que Scout interroge autour des biens. Éteignez-en un pour qu'il ne" +
      " lui demande plus rien."),
    none,
    list,
  ];
}

const KEPT = "Ce que Scout savait déjà reste.";

function stateOfService(service) {
  const { enabled, problem, tried_at } = service;
  const sign = signOf({ ...service, surveyed_at: tried_at });
  if (!enabled) return [sign, "Éteint : Scout ne lui demande plus rien.", KEPT];
  if (problem) {
    const { isAlone, what, next } = waiting(problem);
    return [sign, what, isAlone ? nextTry(service) : next];
  }
  return tried_at ? [sign, ["Interrogé ", time(tried_at), "."]] : [sign, "Pas encore interrogé."];
}

async function turnService(toggle, { key, name }) {
  const enabled = toggle.checked;
  const done = await attempt(toggle, async () => {
    const answer = await put(`/services/${key}`, { enabled });
    still(() => showServices(services.map((one) => (one.key === key ? answer : one))), toggle);
    if (!enabled) say(`${name} : éteint. ${KEPT}`);
    else say(`${name} : Scout s'en servira ${waits(answer) ? "dès qu'il le pourra" : NEXT}.`);
  });
  if (!done) toggle.checked = !enabled;
}

// --- The big sites ----------------------------------------------------------------------------

const BY_ALERTS =
  "Leboncoin, SeLoger, PAP et Bien'ici interdisent les robots : Scout n'ouvre jamais leurs pages." +
  " Il lit les alertes que ces sites vous envoient, dans une boîte mail réservée à cela.";
const HERE =
  "Scout n'ouvre jamais les pages de ces sites. Il lit les alertes qu'ils envoient dans cette" +
  " boîte, sans rien y changer.";
const ASK_FOR_THEM =
  "faites votre recherche, puis créez une alerte vers cette adresse, au rythme le plus rapide" +
  " proposé. S'il faut un compte, créez-le avec la même adresse.";

/** Those that Scout never opens: their listings come by the alerts that they send to a mailbox,
 *  or by the user. Made once: a page drawn again leaves alone what is being typed there.
 *
 * - `show(answer)` writes what the API says of the mailbox: `{ value }`, or `{ error }`.
 * - `draw()` writes again what is known, when the loop has just stopped for instance.
 * - `guide()` opens the steps, for whoever has none.
 */
function drawBigSites() {
  let isGuided = false; // the steps are open
  let isFixing = false; // the user corrects the address, or the name of the server
  let trial = null; // the loop signs in at once: `{ answer, isLong, seen }`

  const form = mailForm(connect);
  let place = false; // where the form is: "steps", the address that it is about, or nowhere
  const placeOf = (one) => {
    if (!one) return isGuided && "steps";
    return (one.status === "refused" || (isFixing && neverReached(one))) && one.address;
  };

  const title = h("h2", { id: "grands-sites", tabindex: -1 }, "Grands sites");
  const about = h("p", { class: "text" });
  const wrong = h("div", { hidden: true });
  const opener = h("div", { class: "row opener", hidden: true },
    button(null, "Brancher mes alertes", () => {
      guide();
      steps.querySelector("h3").focus();
    }),
    h("p", { class: "soft" }, "Quatre étapes, à faire une seule fois."));
  const steps = h("ol", { class: "steps", hidden: true });
  const mailbox = drawMailbox({ fix, tryAgain, disconnect });
  const element = h("section", { class: "stack" }, title,
    h("div", { class: "stack" },
      about, wrong, opener, steps, mailbox.element,
      h("p", {}, h("a", { href: "/ajouter" }, "Ajouter une annonce"),
        " vous-même, par l'extension du navigateur ou par copier-coller."),
    ));

  const isHeld = () =>
    element.contains(document.activeElement) && document.activeElement.checkVisibility();

  function draw() {
    const next = placeOf(box);
    if (next && next !== place) form.prepare(box, isFixing);
    place = next;
    form.label(box);
    write(about, box ? HERE : BY_ALERTS);
    opener.hidden = box !== null || isGuided;
    steps.hidden = box !== null || !isGuided;
    if (steps.hidden) fill(steps);
    else if (!steps.firstChild) fill(steps, stepsTo(form.element));
    mailbox.show(box, trial, place && form.element);
  }

  function show({ value, error }) {
    if (error && box !== undefined) return; // what is known of it stays
    // Someone is writing in the form, and it would go: this will be shown when they are done.
    if (form.isUsed() && placeOf(value) !== place) return;
    const wasHeld = isHeld();
    box = value;
    fill(wrong, error && problem(error, retry));
    wrong.hidden = !error;
    if (trial?.seen && trial.seen !== stamp(box)) endTrial(); // Scout has come back to it since
    draw();
    // Connected in another tab, or read at last: what the keyboard was on may have gone.
    if (wasHeld && !isHeld()) title.focus({ preventScroll: true });
  }

  async function retry(event) {
    await attempt(event.currentTarget, async () => {
      const answer = await settled(api("/mailbox"));
      show(answer);
      sumUp();
      (answer.error ? wrong.querySelector("button") : title).focus();
    });
  }

  function guide() {
    isGuided = true;
    draw();
  }

  function fix() {
    isFixing = true;
    draw();
    form.focus();
  }

  /** The user has changed the mailbox: what was there goes, and the focus with it. */
  function changed(now) {
    box = now;
    isGuided = isFixing = false;
    endTrial();
    form.prepare(null); // nor is anything typed left behind, out of sight
    draw();
    for (const one of element.querySelectorAll("[style]")) one.style.minHeight = "";
    title.focus({ preventScroll: true });
    title.scrollIntoView({ block: "nearest" }); // the page is much shorter without the steps
    sumUp();
    refreshStatus(); // the top bar counts what is wrong with it
  }

  /** What the form gives. Throws the `Refusal` of the API when it does not take it. */
  async function connect(wanted) {
    const before = box?.address;
    const { mailbox: taken, control_id, warning } = await put("/mailbox", wanted);
    isStopped = !control_id; // the top bar may not know it yet
    changed(taken);
    // The password of the one before is still in the keychain, where only its address tells it
    // from the others.
    if (warning) say(before ? `${before} : ${warning}` : warning, { alert: true });
    if (control_id) tryOut(control_id);
    else tell(mailbox.said());
  }

  async function disconnect(event) {
    const { currentTarget } = event;
    const sure = await confirmed("Ne plus lire cette boîte ?",
      `Scout oubliera cette adresse et son mot de passe. ${GONE_OFF}`, "Ne plus la lire");
    if (!sure) return;
    await attempt(currentTarget, async () => {
      const { error } = await change("/mailbox", { method: "DELETE" })
        .then(() => ({}), (refusal) => ({ error: refusal }));
      // Refused, it may be gone all the same: only its password could not be erased.
      const { value } = error ? await settled(api("/mailbox")) : { value: null };
      if (value === null) changed(null);
      if (error) throw error;
      say(`Scout ne lit plus cette boîte. ${GONE_OFF}`);
    });
  }

  /** The loop signs in at once. Its answer is a sentence, a few seconds later. */
  async function tryOut(id) {
    const mine = { answer: null, isLong: false };
    trial = mine;
    draw();
    tell(TRYING);
    while (!mine.answer) {
      try {
        mine.answer = await answerTo(id);
      } catch (error) {
        if (error.status) break; // nobody will answer. Else the dashboard is silent for a while
      }
      if (trial !== mine) return;
      if (mine.answer || mine.isLong) continue;
      mine.isLong = true;
      still(draw);
      tell(mailbox.said());
    }
    const { value = box } = await settled(api("/mailbox"));
    if (trial !== mine) return;
    if (mine.answer) mine.seen = stamp(value);
    else endTrial();
    still(() => {
      show({ value });
      sumUp();
    });
    tell(mine.answer ?? mailbox.said());
  }

  /** The loop has failed to try it. A pass reads it at once, or Scout says why there is none. */
  async function tryAgain({ currentTarget }) {
    const mine = trial;
    await attempt(currentTarget, async () => {
      const words = await ask("run_now");
      if (words) say(words);
      if (trial !== mine) return; // it has been read meanwhile
      endTrial();
      show({ value: box });
    });
  }

  function endTrial() {
    if (trial) tell(null);
    trial = null;
  }
  const stamp = (one) => JSON.stringify(one && [one.status, one.problem, one.read_at]);

  return { element, show, draw, guide };
}

const TRYING = "Scout essaie d'ouvrir cette boîte. Comptez quelques secondes.";
const TRIES_AGAIN = "Scout réessaiera tout seul.";
const NOT_DONE = "Scout n'a pas pu traiter cette demande."; // as `loop.py` begins its answer

/** What keeps Scout from trying again by itself: why, and until when. Nothing when it runs. */
const holding = () => (isStopped ? ["Scout est arrêté", "dès que vous le relancerez"]
  : isPaused ? ["Scout est en pause", "dès qu'il reprendra"] : []);
const silence = () => isMute && ["Scout ne donne plus de nouvelles : la page ",
  h("a", { href: "/etat" }, "« État »"), " vous dira quoi faire."];

/** A problem, and what comes next: stopped, on pause or mute, Scout promises nothing. */
function waiting(problem) {
  const [held, until] = holding();
  const noNews = silence();
  const isAlone = !held && !noNews; // nobody has to help it
  return {
    isAlone,
    what: isAlone ? problem : problem.replace(` ${TRIES_AGAIN}`, ""),
    next: held ? `${held} : il réessaiera ${until}.` : noNews || TRIES_AGAIN,
  };
}

const hasFailed = (trial) => Boolean(trial?.answer?.startsWith(NOT_DONE));

/** Its address may be wrong, or its server. Read once, it was well written. */
const neverReached = ({ status, read_at }) => status === "unreachable" && read_at === null;

/** The mailbox that is connected: its address, how it is doing, and what each site has sent to it.
 *  `show(mailbox, trial, form)` writes it again: `form` goes under what is wrong. `said()` is how
 *  it is doing, in the words that are shown. */
function drawMailbox({ fix, tryAgain, disconnect }) {
  const address = h("strong", { class: "address" });
  const state = h("div", { class: "state" });
  const lost = h("div", { class: "lost", hidden: true });
  const fixer = button("small", "Corriger l'adresse ou le serveur", fix, { hidden: true });
  const again = button("small", "Réessayer", tryAgain, { hidden: true });
  const pages = h("div", { class: "row" }, forPrograms(), twoSteps());
  const place = h("div", { class: "stack again", hidden: true }, pages);
  const todo = h("p", { class: "text" }, `Sur chaque site, ${ASK_FOR_THEM}`);
  const list = h("ul", { class: "sites" });
  const notes = h("p", { class: "small soft" },
    "Une alerte n'arrive pas ? Regardez dans les indésirables de cette boîte. Et si un site vous" +
    " demande de la confirmer, faites-le vous-même : Scout n'ouvre aucun lien.");
  const where = h("p", { class: "small soft" },
    "Ces annonces rejoignent les autres dans « Nouveautés », sauf celles que votre recherche ne" +
    " vise pas : autre commune, autre type de bien.");
  const shown = new Map(); // by key: the line of a site, `{ element, show }`

  const show = (mailbox, trial, form) => {
    element.hidden = !mailbox;
    if (!mailbox) return;
    // An address is copied as it is: `fill` would curve its apostrophes.
    if (address.textContent !== mailbox.address) {
      address.replaceChildren(document.createTextNode(mailbox.address));
    }
    redraw(state, signed(...stateOfMailbox(mailbox, trial)));
    lost.hidden = !mailbox.lost;
    redraw(lost, mailbox.lost > 0 && signed(["unknown", "unknown"],
      `Scout n'a pas réussi à ouvrir ${count(mailbox.lost, "message")} de ces 30 derniers jours.`,
      "Une alerte s'y trouve peut-être : regardez dans cette boîte."));
    fixer.hidden = !neverReached(mailbox) || Boolean(form);
    again.hidden = !hasFailed(trial);
    if (form && !place.contains(form)) place.append(form);
    pages.hidden = mailbox.server !== GMAIL;
    place.hidden = !form;

    const isRead = mailbox.read_at !== null;
    for (const [key, line] of shown) {
      if (mailbox.alerts.some((site) => site.key === key)) continue;
      line.element.remove(); // it wrote to another mailbox, or too long ago
      shown.delete(key);
    }
    for (const site of mailbox.alerts) {
      if (!shown.has(site.key)) {
        const line = sender(site);
        shown.set(site.key, line);
        list.append(line.element);
      }
      shown.get(site.key).show(site, isRead);
    }
    const isMissing = mailbox.alerts.some((site) => !site.received);
    todo.hidden = !isMissing;
    notes.hidden = !isMissing || !isRead;
    where.hidden = !mailbox.alerts.some((site) => site.found);
  };

  const element = h("div", { class: "stack", hidden: true },
    h("div", { class: "stack mail" },
      h("div", { class: "tools" },
        address,
        button("small", ["Copier", h("span", { class: "hidden-text" }, " l'adresse")],
          () => copy(address)),
        button("small", "Ne plus lire cette boîte", disconnect)),
      state, lost,
      h("div", {}, fixer, again)),
    place, todo, list, where, notes);
  return { element, show, said: () => state.innerText };
}

/** Its sign, what matters, then the rest: see `signed`. Scout promises nothing that it can't do
 *  before the user has started it again, for instance. */
function stateOfMailbox({ status, problem, read_at, reading, alerts, server }, trial) {
  const isNew = status === "new";
  const isBegun = alerts.some((site) => site.received); // a large mailbox takes several passes
  const notYet = isBegun ? "Pas encore lue en entier." : "Pas encore lue.";
  const noNews = silence();
  const [held, until] = holding();
  if (isNew && noNews) return [["unknown", "unknown"], notYet, noNews];
  // During a pause, it answers a trial all the same.
  if (isNew && held && (isStopped || !trial)) {
    return [["pause", "pause"], `${held}.`, `Il ouvrira cette boîte ${until}.`];
  }
  if (trial && !trial.answer) {
    const long = "C'est plus long que d'habitude.";
    return [["trying", "again"], "Scout essaie d'ouvrir cette boîte.",
      trial.isLong ? long : "Comptez quelques secondes."];
  }
  if (isWrong({ status })) {
    const { what, next } = waiting(problem);
    const again = status === "unreachable" && !what.includes(TRIES_AGAIN) && [next, " "];
    const last = read_at && (status === "refused" && server === GMAIL
      ? ["Cette boîte s'ouvrait encore ", time(read_at), ". Si vous avez changé le mot de passe du" +
        " compte, Google a annulé celui de Scout."]
      : ["Dernière lecture réussie ", time(read_at), "."]);
    return [["trouble", "alert"], what, (again || last) && [again, last]];
  }
  if (trial) return [hasFailed(trial) ? ["trouble", "alert"] : ["met", "met"], trial.answer];
  if (read_at) return [["met", "met"], ["Lue ", time(read_at), "."]];
  if (reading) {
    return [["trying", "again"], "Scout lit cette boîte.",
      "La première fois, comptez quelques minutes."];
  }
  return [["unknown", "unknown"], notYet,
    `Scout ${isBegun ? "lira la suite" : "la lira"} à son prochain passage.`];
}

/** The line of a big site, which stays where it is: `show(site, isRead)`. */
function sender({ label }) {
  const state = h("div", { class: "state" });
  return {
    element: h("li", { class: "away", tabindex: -1 }, h("p", { class: "name" }, label), state),
    show: (site, isRead) => redraw(state, signed(...whatItSent(site, isRead))),
  };
}

/** What came of its alerts. `isRead`: Scout has looked, else it can't say that there is none. */
function whatItSent({ label, home, received, last_at, found, unread, waiting }, isRead) {
  if (!received) {
    const create = toSite(home, `Créer une alerte sur ${label}`);
    if (!isRead) return [[], create];
    return [["unknown", "unknown"], ["Aucune alerte reçue en 30 jours. ", create]];
  }
  if (!found && !unread && !waiting) {
    return [["unknown", "unknown"], `${count(received, "message")}, mais aucune annonce.`,
      `${label} attend peut-être que vous confirmiez l'alerte : ouvrez cette boîte.`];
  }
  const some = (many) => (many === 1 ? "une" : number(many));
  return [
    found ? ["met", "met"] : ["unknown", "unknown"],
    // Not « trouvées »: the same one often comes in several alerts.
    found ? `${count(found, "annonce lue", "annonces lues")}.` : "Aucune annonce lue.",
    [
      waiting > 0 && `Claude doit encore en lire ${some(waiting)}. `,
      unread > 0 && `Scout n'a pas su en lire ${some(unread)}. `,
      `${count(received, "alerte")} en 30 jours, la dernière `, time(last_at), ".",
    ],
  ];
}

/** A page of Scout may not write to the clipboard (`Permissions-Policy`, in auth.py). It may copy
 *  what is selected, when the user asks for it. */
function copy(element) {
  const selection = getSelection();
  selection.selectAllChildren(element);
  const isDone = document.execCommand("copy");
  if (isDone) selection.removeAllRanges();
  say(isDone ? "Adresse copiée."
    : "Votre navigateur ne l'a pas copiée. Elle est sélectionnée : copiez-la au clavier.");
}

// --- To connect a mailbox --------------------------------------------------------------------

const GMAIL = "imap.gmail.com";

/** Two pages of Google: it only offers the second one once the first one is done. */
const twoSteps = () =>
  toSite("https://myaccount.google.com/signinoptions/two-step-verification",
    "Activer la validation en deux étapes", "button small");
const forPrograms = () =>
  toSite("https://myaccount.google.com/apppasswords",
    "Créer un mot de passe d'application", "button small");

/** What there is to do, once. The form is in the third step. */
const stepsTo = (form) =>
  [
    ["Créez une adresse pour vos alertes",
      h("p", {}, "Une adresse Gmail neuve, gratuite, qui ne servira qu'à cela. Pas votre boîte" +
        " personnelle : le mot de passe de l'étape 2 ouvre une boîte entière."),
      h("div", { class: "row" },
        toSite("https://accounts.google.com/signup", "Créer une adresse Gmail", "button small")),
      h("p", { class: "small soft" }, "D'autres messageries conviennent aussi, mais ni Outlook," +
        " ni Hotmail, ni Proton."),
    ],
    ["Préparez un mot de passe pour Scout",
      h("p", {}, "Google fabrique un mot de passe réservé à Scout : vous n'avez qu'à le copier." +
        " Scout ne connaîtra jamais celui de votre compte. Sur les deux pages qui suivent, le" +
        " rond en haut à droite doit montrer la nouvelle adresse, pas la vôtre : cliquez dessus" +
        " pour en changer."),
      h("div", { class: "row" }, twoSteps()),
      h("p", {}, "C'est obligatoire : sans elle, Google ne donne pas ce mot de passe."),
      h("div", { class: "row" }, forPrograms()),
      h("p", {}, "Dans la case vide, écrivez « Scout », puis cliquez sur « Créer ». Google montre" +
        " 16\u00a0lettres, une seule fois : copiez-les, et laissez sa page ouverte jusqu'à la fin de" +
        " l'étape 3."),
      h("p", { class: "small soft" }, "La seconde page est introuvable ? La validation en deux" +
        " étapes n'est pas encore active."),
      h("p", { class: "small soft" }, "Google n'arrive pas à valider votre identité ? Il connaît" +
        " votre appareil ou votre numéro depuis trop peu de temps. Créez déjà vos alertes, puis" +
        " revenez dans sept jours : Scout lira celles des trente derniers jours."),
    ],
    ["Donnez-les à Scout", form],
    ["Créez une alerte sur chaque site",
      h("p", {}, `Sur Leboncoin, SeLoger, PAP et Bien'ici, ${ASK_FOR_THEM} Une fois la boîte` +
        " branchée, les liens vers ces sites seront ici."),
    ],
  ].map(([title, ...content], index) =>
    h("li", {},
      h("span", { class: "number", "aria-hidden": "true" }, String(index + 1)),
      h("h3", { class: "name", tabindex: -1 },
        h("span", { class: "hidden-text" }, `Étape ${index + 1} : `), title),
      h("div", { class: "stack" }, content),
    ));

/** The address of the mailbox, its password, then its server when the API asks for it.
 *
 * - `connect(wanted)` sends them, and throws a `Refusal` when they won't do: it is shown at the
 *   right field, and what was typed stays. The password goes as soon as it has been taken.
 * - `prepare(mailbox, isWhole)` fills it for this one, or for a first one. `isWhole`: with the name
 *   of its server.
 * - `label(mailbox)` says what is asked for, and leaves alone what is typed.
 * - `isUsed()`: someone is typing in it, or has begun to.
 */
function mailForm(connect) {
  const plain = { autocomplete: "off", spellcheck: "false", autocapitalize: "none" };
  const field = (id, name, more, advice = null) => {
    const hint = h("p", { class: "hint", id: `${id}-hint`, hidden: !advice }, advice);
    const input = h("input", { id, "aria-describedby": hint.id, ...plain, ...more });
    const wrong = errorLine(input);
    const label = h("label", { for: id }, name);
    const element = h("div", { class: "field" }, label, input, hint, wrong.element);
    const advise = (text) => {
      fill(hint, text);
      hint.hidden = !text;
    };
    return { element, input, label, advise, blame: wrong.mend, clear: () => wrong.blame(null) };
  };
  const address = field("mail-address", "Adresse de cette boîte",
    { type: "email", maxlength: 254 });
  const password = field("mail-password", null, { type: "password", maxlength: 200 },
    "Avec Gmail : les 16 lettres, avec ou sans leurs espaces, pas le mot de passe du compte." +
    " Ailleurs, celui de la boîte suffit parfois.");
  const server = field("mail-server", "Serveur de réception (IMAP)", { maxlength: 253 });
  const send = button("main", null, null, { type: "submit" });
  const element = h("form", { class: "stack", novalidate: true, onsubmit: submit },
    address.element, password.element, server.element,
    h("p", { class: "small soft" }, "Le mot de passe est rangé dans le trousseau de votre" +
      " ordinateur, et nulle part ailleurs. Scout lit cette boîte sans rien y changer."),
    h("div", { class: "row" }, send));

  let given = ""; // the address that Scout has filled in
  let known = null; // the domain that the name of the server goes with
  const typed = ({ input }) => input.value.trim();
  const domain = () => typed(address).split("@").at(-1).toLowerCase();
  address.input.addEventListener("input", () => {
    if (domain() !== known) server.element.hidden = true;
  });

  function prepare(mailbox, isWhole = false) {
    given = mailbox?.address ?? "";
    address.input.value = given;
    password.input.value = "";
    server.input.value = mailbox?.server ?? "";
    server.element.hidden = !isWhole;
    server.advise(null);
    known = mailbox && domain();
    for (const one of [address, password, server]) one.clear();
  }

  function label(mailbox) {
    const isRefused = mailbox?.status === "refused";
    write(password.label, isRefused ? "Nouveau mot de passe" : "Mot de passe d'application");
    write(send, isRefused ? "Essayer ce mot de passe" : "Brancher cette boîte");
  }

  async function submit(event) {
    event.preventDefault();
    for (const one of [address, password, server]) one.clear();
    if (!typed(address)) return address.blame("Indiquez l'adresse de cette boîte.");
    if (!typed(password)) return password.blame("Indiquez le mot de passe donné pour Scout.");
    if (!server.element.hidden && !typed(server)) return server.blame("Indiquez ce serveur.");
    const wanted = { address: typed(address), password: typed(password) };
    if (domain() === known) wanted.server = typed(server);
    await attempt(send, async () => {
      try {
        await connect(wanted);
      } catch (error) {
        if (![400, 422].includes(error.status)) throw error;
        refuse(error.message, error.problems[0]?.key);
      }
    });
  }

  /** What the API says of it, at the field that it names. None: the keychain wants no password. */
  function refuse(message, key) {
    if (key !== "server") return (key === "address" ? address : password).blame(message);
    if (!server.element.hidden) return server.blame(message);
    // It does not know where this mailbox is: its words say how to find out.
    known = domain();
    server.element.hidden = false;
    server.advise(message);
    server.input.focus();
  }

  const isUsed = () =>
    element.contains(document.activeElement) || Boolean(password.input.value) ||
    address.input.value !== given;
  const focus = () => address.input.focus();
  return { element, prepare, label, isUsed, focus };
}

// --- The rest of the page ------------------------------------------------------------------

const toSite = (url, words, kind = "out") =>
  h("a", { class: kind, ...outside(url) },
    words, icon("out"), h("span", { class: "hidden-text" }, " dans un nouvel onglet"));

/** What it waits for: a sentence, then a list. */
const shapes = () => [
  shape("min(34rem, 80%)"),
  h("div", { class: "skeleton", style: { height: "60vh" } }),
];

/** Every ten seconds. */
function follow(status) {
  const rests = status.status === "paused";
  if (isStopped === status.alive || isMute !== status.mute || isPaused !== rests) {
    isStopped = !status.alive;
    isMute = status.mute;
    isPaused = rests;
    still(() => {
      bigSites.draw();
      showServices(services);
    });
  }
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
  followMailbox();
  followServices();
}

let heard = Date.now();

/** Once a minute: the loop may have met a trouble, or left one behind. */
async function followServices() {
  if (Date.now() - heard < A_MINUTE) return;
  const before = changes;
  const since = heard;
  heard = Date.now(); // when it is asked: a late answer keeps nothing newer waiting
  const { value, error } = await settled(api("/services"));
  if (error || changes !== before) {
    heard = since; // again in ten seconds
    return;
  }
  still(() => showServices(value));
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
  const since = asked;
  asked = Date.now(); // see `followServices`
  const answer = await api("/agencies").catch(() => null);
  if (!answer || changes !== before) {
    asked = since; // again in ten seconds
    return;
  }
  still(() => {
    showNear(answer);
    sumUp();
  });
}

let looked = Date.now();

/** As long as Scout has not read it. Else once a minute: it may be connected in another tab. */
async function followMailbox() {
  if (box?.status !== "new" && Date.now() - looked < A_MINUTE) return;
  const before = changes;
  const since = looked;
  looked = Date.now(); // see `followServices`
  const { value, error } = await settled(api("/mailbox"));
  if (error || changes !== before) {
    looked = since; // again in ten seconds
    return;
  }
  still(() => {
    bigSites.show({ value });
    sumUp();
  });
}

const bigSites = drawBigSites();
start(render, shapes);
onStatus(follow);
