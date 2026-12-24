/** « Sources »: the sites that Scout reads, how each one is doing, what was asked of it.
 *
 * Those in trouble come first when the page opens. After that, a row never changes place:
 * what is new is written where it stands, and what has not changed is left alone.
 */
import {
  api,
  attempt,
  button,
  clock,
  count,
  day,
  empty,
  fill,
  h,
  icon,
  number,
  onStatus,
  path,
  problem,
  refreshStatus,
  reload,
  say,
  start,
  time,
} from "/static/base.js";

const rows = new Map(); // by the key of the site: `{ site, show }`
let searchless = false; // the user has not said what to look for
const overview = h("p", { class: "text" });

async function render(main) {
  const sites = await api("/sources");
  const held = main.contains(document.activeElement) && document.activeElement.id;
  rows.clear();
  const list = sites.toSorted((one, other) => rank(one) - rank(other)).map(row);
  fill(main,
    h("h1", {}, "Sources"),
    sites.length > 0
      ? [
          overview,
          h("p", { class: "small soft" }, "Éteignez un site pour que Scout n'y cherche plus."),
          h("ul", { class: "sites" }, list),
        ]
      : empty("sign", "Aucun site pour l'instant", [
          "Scout les ajoute la première fois qu'il est lancé. Dans un terminal, tapez ",
          h("code", {}, "scout run"),
          "\u00a0: ils apparaîtront ici tout seuls.",
        ]),
    portals(),
  );
  sumUp();
  if (held) document.getElementById(held)?.focus(); // its switch was made anew
}

/** In trouble first, those that the user has turned off last. */
const rank = (site) => (!site.enabled ? 2 : site.problem ? 0 : 1);

const ALL_OFF =
  "Tous les sites sont éteints\u00a0: Scout n'a nulle part où chercher. Rallumez-en au moins un.";

function sumUp() {
  const read = [...rows.values()].map(({ site }) => site).filter((site) => site.enabled);
  const troubled = read.filter((site) => site.problem).length;
  const some = `dont ${troubled} ${troubled < 2 ? "pose" : "posent"} problème`;
  const how = troubled ? some : "sans problème";
  const all = `Scout consulte ${count(read.length, "site")}, ${how} en ce moment.`;
  // Before the first pass, « sans problème » would say more than Scout knows.
  const ready = `${count(read.length, "site prêt", "sites prêts")}. Scout les consultera`;
  const first = `${ready} dès que votre recherche sera réglée.`;
  const never = searchless && read.every((site) => !site.surveyed_at && !site.problem);
  redraw(overview, !read.length ? ALL_OFF : never ? first : all);
  return read.length;
}

// --- One site -------------------------------------------------------------------------------

function row(first) {
  const { key, label } = first;
  const state = h("div", { class: "stack" });
  const pages = h("p");
  const toggle = h("input", {
    id: `site-${key}`,
    type: "checkbox",
    role: "switch",
    class: "switch",
    "aria-label": `Consulter ${label}`,
    onchange: () => turn(key, toggle),
  });
  const show = (site) => {
    rows.set(key, { site, show });
    toggle.checked = site.enabled;
    redraw(state, describe(site));
    redraw(pages, pagesOf(site));
  };
  show(first);
  return h("li", { class: "site" },
    h("div", { class: "name" }, toggle, h("h2", {}, h("label", { for: toggle.id }, label))),
    h("div", { class: "stack" }, state, more(first, pages)),
  );
}

/** Someone may be reading what has not changed, or listening to it: it stays as it is. */
function redraw(element, children) {
  const next = fill(h("div"), children);
  if (next.textContent !== element.textContent) fill(element, [...next.childNodes]);
}

let changes = 0; // made by the user

async function turn(key, toggle) {
  const enabled = toggle.checked;
  const done = await attempt(toggle, async () => {
    const site = await api(`/sources/${key}`, { method: "PUT", body: { enabled } });
    changes += 1;
    rows.get(key).show(site);
    refreshStatus(); // the top bar counts it, or no longer does
    if (sumUp() === 0) say(ALL_OFF);
    else if (enabled && !waits(site)) {
      say(`Scout consultera ${site.label} à son prochain passage.`);
    }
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

/** Its state behind a sign, then what the user may want to know of it. */
function describe(site) {
  const [finding, picture] = signOf(site);
  const signed = (...words) => h("p", { class: "line" },
    h("span", { class: "sign", data: { finding }, "aria-hidden": "true" }, icon(picture)),
    h("span", {}, words),
  );
  if (!site.enabled) {
    return signed("Vous avez éteint ce site\u00a0: Scout n'y cherche plus rien. ",
      site.online > 0 && "Les annonces déjà trouvées restent dans vos listes.");
  }
  const alone = site.unplaced === 1;
  const unplaced = site.unplaced > 0 && h("p", { class: "small" },
    `${count(site.unplaced, "annonce")} de ce site ${alone ? "est laissée" : "sont laissées"} de` +
    ` côté\u00a0: Scout n'a pas reconnu ${alone ? "sa" : "leur"} commune.`);
  if (!site.problem) return [signed(survey(site)), unplaced];
  return [
    signed(site.problem, " ", nextTry(site)),
    site.status === "paused" && h("p", { class: "small" },
      "Certains sites ne veulent pas de robot\u00a0: Scout respecte leur choix et continue avec" +
      " les autres."),
    h("p", { class: "small soft" }, survey(site)),
    unplaced,
  ];
}

function nextTry(site) {
  if (waits(site)) return ["Prochain essai ", time(site.paused_until), "."];
  return site.status === "paused" ? "Scout réessaiera à son prochain passage." : null;
}

/** Its last complete survey: when, how many listings, and how many where the user looks. */
function survey({ problem, surveyed_at, listed, online }) {
  if (!surveyed_at) {
    return problem ? "Scout n'a encore jamais pu le consulter." : "Pas encore consulté.";
  }
  const near = online ? `dont ${number(online)}` : "aucune";
  const found = listed === null
    ? `${online ? count(online, "annonce") : "aucune annonce"} dans votre zone.`
    : `${count(listed, "annonce")} sur tout le site, ${near} dans votre zone.`;
  const last = problem ? "Dernière visite réussie " : "Consulté ";
  return [last, time(surveyed_at), "\u00a0: ", found];
}

// --- What was asked of it ----------------------------------------------------------------------

const SOME = 15;
const MOST = 200;

/** Folded, and only read when the user opens it. */
function more(site, pages) {
  const journal = h("div", { class: "stack", tabindex: -1 });
  const read = (limit) => api(path(`/sources/${site.key}/requests`, { limit }));
  const load = async () => {
    const again = journal.contains(document.activeElement);
    try {
      const requests = await read(SOME);
      fill(journal, table(requests, site), requests.length === SOME && rest());
    } catch (error) {
      fill(journal, problem(error, load));
    }
    if (again) journal.focus(); // the button of the retry is gone
  };
  // The button leaves its place to the lines that it brings, and the focus to the first.
  const rest = () => {
    const onclick = (event) => attempt(event.currentTarget, async () => {
      fill(journal, table(await read(MOST), site));
      const lines = [...journal.querySelectorAll("tr[tabindex]")];
      (lines[SOME] ?? lines.at(-1)).focus({ preventScroll: true });
    });
    return h("div", { class: "row" },
      button("small", "Voir plus de demandes", onclick));
  };
  return h("details", { ontoggle: (event) => event.currentTarget.open && load() },
    h("summary", {}, "Détails", h("span", { class: "hidden-text" }, `\u00a0: ${site.label}`)),
    h("div", { class: "stack" },
      pages,
      h("p", {}, `Types de biens publiés\u00a0: ${site.kinds.join(", ")}.`),
      h("h3", {}, "Ce que Scout a demandé à ce site"),
      journal,
    ),
  );
}

const pagesOf = (site) =>
  `Pages d'annonces ouvertes ces dernières 24 heures\u00a0: ${number(site.pages_today)}. Scout` +
  ` s'arrête à ${number(site.pages_limit)}, pour ne pas gêner le site.`;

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

// --- The rest of the page ------------------------------------------------------------------

const portals = () =>
  h("section", { class: "stack portals" },
    h("h2", {}, "Pourquoi Leboncoin et SeLoger n'y sont pas"),
    h("p", { class: "text" },
      "Ces sites interdisent les robots\u00a0: Scout ne les ouvre donc jamais. Dans une prochaine" +
      " version, il lira les alertes qu'ils vous envoient par e-mail, et une extension de" +
      " navigateur lui transmettra l'annonce que vous regardez."),
  );

let last = null;

/** During a pass, and once it has ended, the rows tell what came out of it. */
async function follow({ runs, silent, working_on, lacks }) {
  if (searchless !== (lacks === "search")) {
    searchless = !searchless;
    if (rows.size) sumUp();
  }
  const news = JSON.stringify(runs[0] ?? null);
  if (silent || (news === last && !working_on.length)) return;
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
    reload(document.getElementById("main"), render);
    return;
  }
  for (const site of sites) rows.get(site.key).show(site);
  sumUp();
}

start(render);
onStatus(follow);
